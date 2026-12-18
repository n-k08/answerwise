-- Run once in the Supabase SQL Editor.
create table if not exists public.documents (
  id text primary key,
  collection text not null,
  body jsonb not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists documents_collection_idx on public.documents (collection);
alter table public.documents enable row level security;
