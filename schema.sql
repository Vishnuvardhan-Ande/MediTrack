-- MediTrack Phase 1 Supabase setup.
-- Run the complete script in the Supabase SQL Editor for the intended project.
-- App requests use the signed-in user's access token and the public anon key; never use service_role.

create table if not exists public.medicines (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null check (char_length(name) between 1 and 160),
  expiry_date text not null,
  manufacturing_date text,
  batch_number text,
  image_path text not null,
  verification_confirmed boolean not null default false,
  verified_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint medicines_expiry_date_format check (expiry_date ~ '^([0-9]{4}-[0-9]{2}|[0-9]{4}-[0-9]{2}-[0-9]{2})$'),
  constraint medicines_manufacturing_date_format check (
    manufacturing_date is null or manufacturing_date ~ '^([0-9]{4}-[0-9]{2}|[0-9]{4}-[0-9]{2}-[0-9]{2})$'
  ),
  constraint medicines_require_confirmation check (verification_confirmed = true and verified_at is not null)
);

create index if not exists medicines_user_created_idx on public.medicines (user_id, created_at desc);
create index if not exists medicines_user_expiry_idx on public.medicines (user_id, expiry_date);

alter table public.medicines enable row level security;

drop policy if exists "Users can read their own medicines" on public.medicines;
create policy "Users can read their own medicines"
  on public.medicines for select to authenticated
  using ((select auth.uid()) = user_id);

drop policy if exists "Users can insert their own verified medicines" on public.medicines;
create policy "Users can insert their own verified medicines"
  on public.medicines for insert to authenticated
  with check (
    (select auth.uid()) = user_id
    and verification_confirmed = true
    and verified_at is not null
  );

drop policy if exists "Users can update their own medicines" on public.medicines;
create policy "Users can update their own medicines"
  on public.medicines for update to authenticated
  using ((select auth.uid()) = user_id)
  with check (
    (select auth.uid()) = user_id
    and verification_confirmed = true
    and verified_at is not null
  );

drop policy if exists "Users can delete their own medicines" on public.medicines;
create policy "Users can delete their own medicines"
  on public.medicines for delete to authenticated
  using ((select auth.uid()) = user_id);

-- Private image bucket. Each object path is <auth-user-uuid>/<random-file-name>.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'medicine-images',
  'medicine-images',
  false,
  8388608,
  array['image/jpeg', 'image/png']
)
on conflict (id) do update set
  name = excluded.name,
  public = false,
  file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists "Users can read their own medicine images" on storage.objects;
create policy "Users can read their own medicine images"
  on storage.objects for select to authenticated
  using (
    bucket_id = 'medicine-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

drop policy if exists "Users can upload their own medicine images" on storage.objects;
create policy "Users can upload their own medicine images"
  on storage.objects for insert to authenticated
  with check (
    bucket_id = 'medicine-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

drop policy if exists "Users can update their own medicine images" on storage.objects;
create policy "Users can update their own medicine images"
  on storage.objects for update to authenticated
  using (
    bucket_id = 'medicine-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  )
  with check (
    bucket_id = 'medicine-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

drop policy if exists "Users can delete their own medicine images" on storage.objects;
create policy "Users can delete their own medicine images"
  on storage.objects for delete to authenticated
  using (
    bucket_id = 'medicine-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );
