-- One row per saved student profile. Aadhaar is AES-256-GCM encrypted by the app before it is stored.
create table if not exists public.student_profiles (
  id text primary key,
  data jsonb not null,
  updated_at timestamptz not null default now()
);

-- RLS on with NO policies: the anon/publishable key can read nothing.
-- Only the local backend, using the secret key, can access these rows.
alter table public.student_profiles enable row level security;
revoke all on public.student_profiles from anon, authenticated;

insert into storage.buckets (id, name, public)
values ('student-documents', 'student-documents', false)
on conflict (id) do nothing;
