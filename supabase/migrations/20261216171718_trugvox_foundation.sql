-- Initial cloud contract. Apply only after selecting an authorized project.
begin;
create table public.organizations(id uuid primary key, name text not null);
create table public.memberships(
 id uuid primary key, organization_id uuid not null references public.organizations(id),
 user_id uuid not null references auth.users(id), role text not null check(role in ('admin','reviewer','viewer')),
 region text, store_id text, hr_access boolean not null default false);
create index memberships_user_org on public.memberships(user_id,organization_id);
alter table public.organizations enable row level security;
alter table public.memberships enable row level security;
create policy self_membership on public.memberships for select to authenticated using(user_id=(select auth.uid()));
create policy member_org on public.organizations for select to authenticated using(exists(
 select 1 from public.memberships m where m.organization_id=organizations.id and m.user_id=(select auth.uid())));

create table public.complaints(
 id uuid primary key, organization_id uuid not null references public.organizations(id),
 store_id text not null, region text not null, original_text text not null,
 sensitive_hr boolean not null default false, version integer not null default 1 check(version>0),
 payload jsonb not null default '{}', human_review jsonb, updated_at timestamptz not null default now());
alter table public.complaints enable row level security;
create index complaints_org_store on public.complaints(organization_id,store_id);
create policy scoped_read on public.complaints for select to authenticated using(exists(
 select 1 from public.memberships m where m.user_id=(select auth.uid()) and m.organization_id=complaints.organization_id
 and (m.role='admin' or ((m.region is null or m.region=complaints.region) and (m.store_id is null or m.store_id=complaints.store_id)))
 and (not complaints.sensitive_hr or m.hr_access)));
create policy scoped_insert on public.complaints for insert to authenticated with check(exists(
 select 1 from public.memberships m where m.user_id=(select auth.uid()) and m.organization_id=complaints.organization_id
 and m.role in ('admin','reviewer') and (m.region is null or m.region=complaints.region)
 and (m.store_id is null or m.store_id=complaints.store_id) and (not complaints.sensitive_hr or m.hr_access)));
create policy scoped_update on public.complaints for update to authenticated using(exists(
 select 1 from public.memberships m where m.user_id=(select auth.uid()) and m.organization_id=complaints.organization_id
 and m.role in ('admin','reviewer') and (m.region is null or m.region=complaints.region)
 and (m.store_id is null or m.store_id=complaints.store_id) and (not complaints.sensitive_hr or m.hr_access)))
 with check(exists(select 1 from public.memberships m where m.user_id=(select auth.uid()) and m.organization_id=complaints.organization_id
 and m.role in ('admin','reviewer') and (m.region is null or m.region=complaints.region)
 and (m.store_id is null or m.store_id=complaints.store_id) and (not complaints.sensitive_hr or m.hr_access)));

create table public.audit_events(
 id bigint generated always as identity primary key,
 complaint_id uuid not null references public.complaints(id), actor uuid not null,
 version integer not null, event text not null, created_at timestamptz not null default now());
alter table public.audit_events enable row level security;
create policy evidence_audit_read on public.audit_events for select to authenticated using(
 exists(select 1 from public.complaints c where c.id=audit_events.complaint_id));
create policy evidence_audit_append on public.audit_events for insert to authenticated with check(
 actor=(select auth.uid()) and exists(select 1 from public.complaints c where c.id=audit_events.complaint_id));
grant select,insert on public.audit_events to authenticated;
grant usage on sequence public.audit_events_id_seq to authenticated;
revoke all on public.audit_events from anon;
create function public.trugvox_preserve_evidence() returns trigger language plpgsql security invoker
set search_path=public,pg_temp as $$ begin
 if new.id<>old.id or new.organization_id<>old.organization_id or new.store_id<>old.store_id
 or new.region<>old.region or new.original_text<>old.original_text or new.sensitive_hr<>old.sensitive_hr then
 raise exception 'Original evidence and scope are immutable'; end if;
 if new.version=old.version then new.version=old.version+1;
 elsif new.version<>old.version+1 then raise exception 'Invalid version increment'; end if;
 new.updated_at=now(); return new; end $$;
create trigger preserve_original before update on public.complaints for each row execute function public.trugvox_preserve_evidence();
create function public.trugvox_audit_change() returns trigger language plpgsql security invoker
set search_path=public,pg_temp as $$ begin
 if auth.uid() is not null then
 insert into public.audit_events(complaint_id,actor,version,event) values(new.id,auth.uid(),new.version,TG_OP);
 end if; return new; end $$;
create trigger audit_complaint after insert or update on public.complaints for each row execute function public.trugvox_audit_change();
revoke all on function public.trugvox_preserve_evidence(),public.trugvox_audit_change() from public;

-- Invoker function keeps RLS in effect. Never overwrite a correction from a different version.
create function public.trugvox_sync_complaint(p_id uuid,p_expected_version integer,p_document jsonb)
returns jsonb language plpgsql security invoker set search_path=public,pg_temp as $$
declare current_row public.complaints; result public.complaints;
begin
 select * into current_row from public.complaints where id=p_id for update;
 if not found then
   if p_expected_version<>0 then raise sqlstate 'PT409' using message='Version conflict'; end if;
   insert into public.complaints(id,organization_id,store_id,region,original_text,sensitive_hr,payload)
   values(p_id,(p_document->>'organization_id')::uuid,p_document->>'store_id',p_document->>'region',
          p_document->>'original_text',coalesce((p_document->>'sensitive_hr')::boolean,false),p_document)
   returning * into result;
 else
   if current_row.version<>p_expected_version then raise sqlstate 'PT409' using message='Version conflict'; end if;
   -- Immutable original evidence and scope; edits to these fields require a separate reviewed operation.
   if p_document->>'original_text' is distinct from current_row.original_text
      or p_document->>'store_id' is distinct from current_row.store_id
      or p_document->>'region' is distinct from current_row.region
      or (p_document->>'organization_id')::uuid is distinct from current_row.organization_id
      or coalesce((p_document->>'sensitive_hr')::boolean,false) is distinct from current_row.sensitive_hr then
       raise exception 'Original evidence and scope are immutable';
   end if;
   update public.complaints set payload=p_document,version=version+1,updated_at=now()
     where id=p_id returning * into result;
 end if;
 return to_jsonb(result);
end $$;
revoke all on function public.trugvox_sync_complaint(uuid,integer,jsonb) from public;
grant execute on function public.trugvox_sync_complaint(uuid,integer,jsonb) to authenticated;
revoke all on public.organizations,public.memberships,public.complaints from anon;
grant select on public.organizations,public.memberships to authenticated;
grant select,insert,update on public.complaints to authenticated;
commit;
