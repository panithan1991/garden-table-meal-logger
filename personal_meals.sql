-- Run once in the Supabase SQL Editor of the dedicated Meal Logger project.
-- A separate table leaves all legacy lab rows and their permissions intact.
begin;
create table public.personal_meal_logs (
    id uuid primary key,
    user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
    meal_date date not null,
    meal_type text not null check (meal_type in ('มื้อเช้า', 'มื้อกลางวัน', 'มื้อเย็น', 'ของว่าง')),
    menu_name text not null check (length(trim(menu_name)) between 1 and 160),
    total_calories numeric(6,2) not null check (total_calories >= 0),
    protein_g numeric(6,2) not null check (protein_g >= 0),
    carbs_g numeric(6,2) not null check (carbs_g >= 0),
    fat_g numeric(6,2) not null check (fat_g >= 0),
    mongo_detail_id text not null unique check (mongo_detail_id = id::text),
    created_at timestamptz not null default now()
);
create index personal_meals_owner_day
    on public.personal_meal_logs (user_id, meal_date, created_at, id);
alter table public.personal_meal_logs enable row level security;
revoke all on table public.personal_meal_logs from public, anon, authenticated;
grant select, insert on table public.personal_meal_logs to authenticated;
create policy personal_meal_read_own on public.personal_meal_logs
    for select to authenticated using (user_id = (select auth.uid()));
create policy personal_meal_add_own on public.personal_meal_logs
    for insert to authenticated with check (user_id = (select auth.uid()));
commit;
