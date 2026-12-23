-- Founder OS schema. Prefixed fos_ so it coexists with the AI-Form-Filler tables
-- in the same project. Structured truth lives here; vectors live in fos_memory_chunks.
-- Run in Supabase SQL Editor, or via `supabase db push`. Safe to re-run (if not exists).

create extension if not exists vector with schema extensions;
create extension if not exists pgcrypto;

-- ---------- profiles & preferences ----------
create table if not exists public.fos_user_profiles (
  id          uuid primary key default gen_random_uuid(),
  display_name text not null default '',
  preferences jsonb not null default '{}'::jsonb,   -- working hours, routine, notification prefs
  data        jsonb not null default '{}'::jsonb,   -- background, strengths, notes
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);

-- ---------- memory (long-term) ----------
-- One row per remembered fact/decision/experience. Category: personal|business|learning|decision|preference|other
create table if not exists public.fos_memory_items (
  id         uuid primary key default gen_random_uuid(),
  category   text not null default 'other',
  title      text not null default '',
  content    text not null default '',
  data       jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Embedded chunks for hybrid retrieval. BGE-M3 = 1024 dimensions.
create table if not exists public.fos_memory_chunks (
  id              uuid primary key default gen_random_uuid(),
  memory_id       uuid not null references public.fos_memory_items(id) on delete cascade,
  chunk_text      text not null,
  embedding       extensions.vector(1024),
  embedding_model text not null default 'bge-m3',
  search_tsv      tsvector generated always as (to_tsvector('simple', chunk_text)) stored,
  created_at      timestamptz not null default now()
);
create index if not exists fos_memory_chunks_embedding_idx
  on public.fos_memory_chunks using hnsw (embedding extensions.vector_cosine_ops);
create index if not exists fos_memory_chunks_tsv_idx
  on public.fos_memory_chunks using gin (search_tsv);

-- ---------- conversations ----------
create table if not exists public.fos_conversations (
  id         uuid primary key default gen_random_uuid(),
  title      text not null default '',
  data       jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create table if not exists public.fos_messages (
  id              uuid primary key default gen_random_uuid(),
  conversation_id uuid not null references public.fos_conversations(id) on delete cascade,
  role            text not null,          -- user | assistant
  content         text not null,
  actions         jsonb not null default '[]'::jsonb,
  created_at      timestamptz not null default now()
);

-- ---------- projects, goals, tasks (operational truth) ----------
create table if not exists public.fos_projects (
  id         uuid primary key default gen_random_uuid(),
  name       text not null default '',
  status     text not null default 'planned',  -- planned|active|paused|done
  data       jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.fos_goals (
  id         uuid primary key default gen_random_uuid(),
  title      text not null default '',
  status     text not null default 'active',
  progress   int  not null default 0,           -- 0..100, updated from real reports only
  data       jsonb not null default '{}'::jsonb, -- why, milestones[], deadline, category
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.fos_tasks (
  id               uuid primary key default gen_random_uuid(),
  title            text not null default '',
  status           text not null default 'todo', -- todo|doing|done
  priority         text not null default 'medium',
  due_at           timestamptz,
  estimate_minutes int  not null default 45,
  data             jsonb not null default '{}'::jsonb, -- project_id, goal_id, notes
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  completed_at     timestamptz
);
create index if not exists fos_tasks_status_due_idx on public.fos_tasks (status, due_at);

create table if not exists public.fos_daily_plans (
  id         uuid primary key default gen_random_uuid(),
  plan_date  date not null,
  data       jsonb not null default '{}'::jsonb,  -- blocks[], overflow[], notes
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (plan_date)
);

create table if not exists public.fos_learning_logs (
  id         uuid primary key default gen_random_uuid(),
  topic      text not null default '',
  minutes    int  not null default 0,
  data       jsonb not null default '{}'::jsonb,  -- resource, notes, skill progress
  created_at timestamptz not null default now()
);

create table if not exists public.fos_reminders (
  id         uuid primary key default gen_random_uuid(),
  text       text not null default '',
  remind_at  timestamptz not null,
  status     text not null default 'pending',    -- pending|sent|dismissed
  data       jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create table if not exists public.fos_automation_rules (
  id         uuid primary key default gen_random_uuid(),
  name       text not null default '',
  kind       text not null default '',           -- daily_checkin|weekly_review|overdue_scan|...
  schedule   text not null default '',           -- cron expression or human rule
  enabled    boolean not null default true,
  data       jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- ---------- audit + worker queue ----------
create table if not exists public.fos_action_logs (
  id         uuid primary key default gen_random_uuid(),
  tool       text not null,
  input      jsonb not null default '{}'::jsonb,
  output     jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create table if not exists public.fos_jobs (
  id         uuid primary key default gen_random_uuid(),
  kind       text not null,                       -- reminder_due|daily_plan|weekly_review|followup_scan
  payload    jsonb not null default '{}'::jsonb,
  status     text not null default 'pending',     -- pending|running|done|failed
  run_after  timestamptz not null default now(),
  created_at timestamptz not null default now(),
  done_at    timestamptz
);

-- ---------- hybrid search RPC (semantic + keyword, fused with RRF) ----------
create or replace function public.fos_hybrid_search(
  p_query_text text,
  p_embedding  extensions.vector(1024),
  p_count      int default 8,
  p_model      text default 'bge-m3'
)
returns table (memory_id uuid, chunk_text text, category text, title text, score float)
language plpgsql
as $$
begin
  return query
  with semantic as (
    select c.id, row_number() over (order by c.embedding <=> p_embedding) as rank_ix
    from public.fos_memory_chunks c
    where c.embedding_model = p_model and c.embedding is not null
    order by c.embedding <=> p_embedding
    limit greatest(p_count * 3, 30)
  ),
  fulltext as (
    select c.id, row_number() over (order by ts_rank(c.search_tsv, plainto_tsquery('simple', p_query_text)) desc) as rank_ix
    from public.fos_memory_chunks c
    where c.search_tsv @@ plainto_tsquery('simple', p_query_text)
    limit greatest(p_count * 3, 30)
  )
  select m.id, c.chunk_text, m.category, m.title,
         (coalesce(1.0 / (50 + s.rank_ix), 0) + coalesce(1.0 / (50 + f.rank_ix), 0))::float as score
  from semantic s
  full outer join fulltext f on s.id = f.id
  join public.fos_memory_chunks c on c.id = coalesce(s.id, f.id)
  join public.fos_memory_items m on m.id = c.memory_id
  order by score desc
  limit least(p_count, 30);
end;
$$;

-- ---------- RLS: locked. Only the backend (secret key, bypasses RLS) may access. ----------
do $$
declare t text;
begin
  foreach t in array array[
    'fos_user_profiles','fos_memory_items','fos_memory_chunks','fos_conversations','fos_messages',
    'fos_projects','fos_goals','fos_tasks','fos_daily_plans','fos_learning_logs','fos_reminders',
    'fos_automation_rules','fos_action_logs','fos_jobs'
  ] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon, authenticated', t);
  end loop;
end $$;

-- ---------- optional: daily 08:00 job enqueue (requires pg_cron) ----------
-- create extension if not exists pg_cron;
-- select cron.schedule('fos-daily-jobs', '0 2 * * *', $$
--   insert into public.fos_jobs(kind, run_after) values ('followup_scan', now());
-- $$);
