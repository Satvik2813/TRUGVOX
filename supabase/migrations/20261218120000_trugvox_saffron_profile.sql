-- Saffron Retail Group (fictional customer from the ZENITH RT-05 brief) as the organization using TRUGVOX.
-- Adds profile columns, full store details, department heads and the official issue taxonomy.
-- organizations.name stays 'TRUGVOX' because the planned-member trigger looks the organization up by that name.

alter table public.organizations add column if not exists display_name text;
alter table public.organizations add column if not exists description text;
alter table public.organizations add column if not exists website text;

alter table public.stores add column if not exists city text;
alter table public.stores add column if not exists state text;
alter table public.stores add column if not exists format text;
alter table public.stores add column if not exists size_sqft integer check (size_sqft is null or size_sqft > 0);
alter table public.stores add column if not exists avg_weekly_footfall integer check (avg_weekly_footfall is null or avg_weekly_footfall >= 0);
alter table public.stores add column if not exists opened_date date;

alter table public.regions add column if not exists owner_role text;
alter table public.departments add column if not exists head_role text;

create table if not exists public.issue_types (
  organization_id uuid not null references public.organizations(id),
  id text not null,
  name text not null,
  owner_department text,
  policy_floor text not null check (policy_floor in ('low','medium','high','critical')),
  actionable_category boolean not null,
  description text,
  primary key (organization_id, id),
  foreign key (organization_id, owner_department) references public.departments(organization_id, code)
);
alter table public.issue_types enable row level security;
drop policy if exists issue_type_directory on public.issue_types;
create policy issue_type_directory on public.issue_types for select to authenticated using (exists (
  select 1 from public.memberships m where m.organization_id = issue_types.organization_id and m.user_id = (select auth.uid())));
revoke insert, update, delete on public.issue_types from anon, authenticated;
