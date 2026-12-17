-- Owner-approved allow-list: when a Supabase Auth user with a planned email is created
-- (passwords are set by the owner in the dashboard), give it its TRUGVOX membership and profile.
create table if not exists trugvox_internal.planned_members (
  email text primary key,
  display_name text not null,
  role text not null check (role in ('admin','reviewer','viewer')),
  region text,
  store_id text,
  hr_access boolean not null default false
);
alter table trugvox_internal.planned_members enable row level security;
revoke all on trugvox_internal.planned_members from anon, authenticated;

insert into trugvox_internal.planned_members(email, display_name, role, region, store_id, hr_access) values
  ('admin@trugvox.test', 'TRUGVOX admin', 'admin', null, null, true),
  ('server@trugvox.test', 'TRUGVOX delivery server', 'admin', null, null, true),
  ('staff.south@trugvox.test', 'Staff Notes · South', 'reviewer', 'South', null, false),
  ('agent@trugvox.test', 'Call Centre agent', 'reviewer', null, null, false),
  ('storeops@trugvox.test', 'Store Ops', 'reviewer', null, null, false),
  ('hr@trugvox.test', 'HR', 'reviewer', null, null, true),
  ('supplychain@trugvox.test', 'Supply Chain', 'reviewer', null, null, false),
  ('merchandising@trugvox.test', 'Merchandising', 'reviewer', null, null, false),
  ('digital@trugvox.test', 'Digital', 'reviewer', null, null, false)
on conflict (email) do nothing;

create or replace function trugvox_internal.apply_planned_member(target auth.users)
returns void language plpgsql security definer set search_path = '' as $$
declare
  plan trugvox_internal.planned_members%rowtype;
  org uuid;
begin
  select * into plan from trugvox_internal.planned_members where email = lower(target.email);
  if not found then return; end if;
  select id into org from public.organizations where name = 'TRUGVOX' limit 1;
  if org is null then return; end if;
  insert into public.profiles(user_id, display_name) values (target.id, plan.display_name)
    on conflict (user_id) do nothing;
  if not exists (select 1 from public.memberships m where m.user_id = target.id and m.organization_id = org) then
    insert into public.memberships(id, organization_id, user_id, role, region, store_id, hr_access)
      values (gen_random_uuid(), org, target.id, plan.role, plan.region, plan.store_id, plan.hr_access);
  end if;
end $$;
revoke all on function trugvox_internal.apply_planned_member(auth.users) from public, anon, authenticated;

create or replace function trugvox_internal.on_auth_user_created()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  perform trugvox_internal.apply_planned_member(new);
  return new;
end $$;
revoke all on function trugvox_internal.on_auth_user_created() from public, anon, authenticated;

drop trigger if exists trugvox_planned_member on auth.users;
create trigger trugvox_planned_member after insert on auth.users
  for each row execute function trugvox_internal.on_auth_user_created();

-- Apply to planned users that already exist.
select trugvox_internal.apply_planned_member(u) from auth.users u
  where lower(u.email) in (select email from trugvox_internal.planned_members);
