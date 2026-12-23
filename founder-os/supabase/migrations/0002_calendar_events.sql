-- Founder OS calendar events (ICS import / feed sync). Busy blocks for the planner.
create extension if not exists vector with schema extensions;

create table if not exists public.fos_calendar_events (
  id         uuid primary key default gen_random_uuid(),
  uid        text not null unique,          -- iCalendar UID; dedupes re-imports
  title      text not null default '',
  starts_at  timestamptz not null,
  ends_at    timestamptz not null,
  location   text not null default '',
  data       jsonb not null default '{}'::jsonb,  -- description etc.
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists fos_calendar_events_start_idx
  on public.fos_calendar_events (starts_at);

alter table public.fos_calendar_events enable row level security;
revoke all on public.fos_calendar_events from anon, authenticated;
