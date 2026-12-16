begin;

create function public.trugvox_scope(org uuid, area text, shop text, restricted boolean)
returns boolean language sql stable security invoker set search_path = '' as $$
  select exists (
    select 1 from public.memberships m
    where m.user_id = (select auth.uid()) and m.organization_id = org
      and (m.region is null or m.region = area)
      and (m.store_id is null or m.store_id = shop)
      and (not restricted or m.hr_access)
  )
$$;
revoke all on function public.trugvox_scope(uuid,text,text,boolean) from public, anon;
grant execute on function public.trugvox_scope(uuid,text,text,boolean) to authenticated;

create table public.profiles (
  user_id uuid primary key references auth.users(id), display_name text not null,
  updated_at timestamptz not null default now()
);
create table public.regions (
  organization_id uuid references public.organizations(id), code text, name text not null,
  primary key (organization_id,code)
);
create table public.stores (
  organization_id uuid, region text, code text, name text not null,
  primary key (organization_id,region,code),
  foreign key (organization_id,region) references public.regions(organization_id,code)
);
create table public.departments (
  organization_id uuid references public.organizations(id), code text, name text not null,
  primary key (organization_id,code)
);
insert into public.regions select distinct organization_id,region,region from public.complaints;
insert into public.stores select distinct organization_id,region,store_id,store_id from public.complaints;
alter table public.complaints add foreign key (organization_id,region,store_id)
  references public.stores(organization_id,region,code);
alter table public.complaints add unique (organization_id,id);
alter table public.complaints add constraint hr_review_requires_restricted_evidence
  check (sensitive_hr or (human_review->>'department' is distinct from 'HR'
    and payload->'local_review'->>'department' is distinct from 'HR')) not valid;
drop policy scoped_read on public.complaints;
create policy scoped_read on public.complaints for select to authenticated
  using(public.trugvox_scope(organization_id,region,store_id,sensitive_hr
    or coalesce(human_review->>'department'='HR',false)
    or coalesce(payload->'local_review'->>'department'='HR',false)));

create table public.model_versions (
  organization_id uuid references public.organizations(id), id text,
  manifest jsonb not null check (jsonb_typeof(manifest)='object'),
  created_at timestamptz not null default now(), primary key (organization_id,id)
);
create table public.predictions (
  id uuid primary key, organization_id uuid not null, complaint_id uuid not null, model_version text not null,
  issue_type_id text not null, severity text not null check (severity in ('low','medium','high','critical')),
  actionable boolean not null, confidence double precision check (confidence between 0 and 1),
  created_at timestamptz not null default now(),
  foreign key (organization_id,complaint_id) references public.complaints(organization_id,id),
  foreign key (organization_id,model_version) references public.model_versions(organization_id,id)
);
create table public.incidents (
  id uuid primary key, organization_id uuid not null, complaint_id uuid not null,
  title text not null, department text, sensitive_hr boolean not null default false,
  state text not null check (state in ('DETECTED','ASSIGNED','ACKNOWLEDGED','INVESTIGATING',
    'ACTION_TAKEN','VERIFIED','RESOLVED','DISMISSED')),
  version integer not null default 1 check (version>0), updated_at timestamptz not null default now(),
  check (department is distinct from 'HR' or sensitive_hr),
  unique (id,complaint_id),
  foreign key (organization_id,complaint_id) references public.complaints(organization_id,id),
  foreign key (organization_id,department) references public.departments(organization_id,code)
);
create table public.incident_events (
  id uuid primary key, incident_id uuid not null references public.incidents(id),
  actor uuid references auth.users(id), state text not null, note text not null,
  created_at timestamptz not null default now()
);
create table public.evidence_references (
  id uuid primary key, complaint_id uuid not null references public.complaints(id), incident_id uuid,
  kind text not null check (kind in ('text_span','audio','transcript','attachment')),
  reference jsonb not null check (jsonb_typeof(reference)='object'),
  foreign key (incident_id,complaint_id) references public.incidents(id,complaint_id)
);
create table public.human_reviews (
  id uuid primary key default gen_random_uuid(), complaint_id uuid not null references public.complaints(id),
  complaint_version integer not null check (complaint_version>0), reviewer uuid references auth.users(id),
  decision jsonb not null check (jsonb_typeof(decision)='object'), created_at timestamptz not null default now(),
  unique (complaint_id,complaint_version)
);
create table public.processing_jobs (
  id uuid primary key, complaint_id uuid not null references public.complaints(id),
  kind text not null, state text not null check (state in ('BLOCKED','PENDING','RUNNING','DONE','FAILED','REVIEW_REQUIRED')),
  attempts integer not null default 0 check (attempts>=0), next_attempt timestamptz,
  updated_at timestamptz not null default now(), unique (complaint_id,kind)
);
create table public.sync_events (
  id text primary key, complaint_id uuid not null references public.complaints(id),
  local_version integer not null check (local_version>0), cloud_version integer not null check (cloud_version>0),
  received_at timestamptz not null default now()
);
create table public.regional_reports (
  id uuid primary key, organization_id uuid not null, region text not null, period_start date not null,
  period_end date not null check (period_end>=period_start), format text not null check (format in ('csv','xlsx','pdf','json')),
  sensitive_hr boolean not null default false, artifact_reference text, created_at timestamptz not null default now(),
  foreign key (organization_id,region) references public.regions(organization_id,code)
);

-- Dashboard signals contain scope and activity type only.
create table public.workspace_signals (
  id bigint generated always as identity primary key, organization_id uuid not null references public.organizations(id),
  region text, store_id text, sensitive_hr boolean not null, resource text not null,
  created_at timestamptz not null default now()
);
create index workspace_signals_recent on public.workspace_signals(organization_id,id desc);
create index incident_complaint on public.incidents(complaint_id);
create index incident_events_incident on public.incident_events(incident_id);
create index prediction_complaint on public.predictions(complaint_id);
create index evidence_complaint on public.evidence_references(complaint_id);
create index sync_complaint on public.sync_events(complaint_id);

do $$
declare name text;
begin
  foreach name in array array['profiles','regions','stores','departments','model_versions','predictions',
    'incidents','incident_events','evidence_references','human_reviews','processing_jobs','sync_events',
    'regional_reports','workspace_signals']
  loop
    execute format('alter table public.%I enable row level security',name);
    execute format('revoke all on public.%I from public, anon, authenticated',name);
    execute format('grant select on public.%I to authenticated',name);
  end loop;
end $$;
create policy own_profile on public.profiles for select to authenticated using(user_id=(select auth.uid()));
create policy region_directory on public.regions for select to authenticated using(exists (
  select 1 from public.memberships m where m.organization_id=regions.organization_id
    and (m.region is null or m.region=regions.code)
    and (m.store_id is null or exists(select 1 from public.stores s
      where s.organization_id=regions.organization_id and s.region=regions.code and s.code=m.store_id))
));
create policy store_directory on public.stores for select to authenticated
  using(public.trugvox_scope(organization_id,region,code,false));
create policy department_directory on public.departments for select to authenticated using(exists (
  select 1 from public.memberships m where m.organization_id=departments.organization_id
    and (departments.code<>'HR' or m.hr_access)
));
create policy model_directory on public.model_versions for select to authenticated using(exists (
  select 1 from public.memberships m where m.organization_id=model_versions.organization_id
));
create policy visible_incident on public.incidents for select to authenticated using(exists (
  select 1 from public.complaints c where c.id=incidents.complaint_id
    and public.trugvox_scope(c.organization_id,c.region,c.store_id,c.sensitive_hr or incidents.sensitive_hr)
));
create policy visible_incident_event on public.incident_events for select to authenticated
  using(exists(select 1 from public.incidents i where i.id=incident_events.incident_id));
create policy visible_evidence on public.evidence_references for select to authenticated
  using(exists(select 1 from public.complaints c where c.id=evidence_references.complaint_id)
    and (incident_id is null or exists(select 1 from public.incidents i where i.id=evidence_references.incident_id)));
do $$
declare name text;
begin
  foreach name in array array['predictions','processing_jobs','sync_events']
  loop
    execute format('create policy visible_complaint on public.%1$I for select to authenticated
      using(exists(select 1 from public.complaints c where c.id=%1$I.complaint_id))',name);
  end loop;
end $$;
create policy visible_human_review on public.human_reviews for select to authenticated using(exists (
  select 1 from public.complaints c where c.id=human_reviews.complaint_id and public.trugvox_scope(
    c.organization_id,c.region,c.store_id,c.sensitive_hr or coalesce(human_reviews.decision->>'department'='HR',false))
));
create policy report_scope on public.regional_reports for select to authenticated
  using(public.trugvox_scope(organization_id,region,null,sensitive_hr));
create policy signal_scope on public.workspace_signals for select to authenticated
  using(public.trugvox_scope(organization_id,region,store_id,sensitive_hr));

-- The existing complaint RPC stays security-invoker. Its trigger alone can emit audit-derived rows.
create schema if not exists trugvox_internal;
revoke all on schema trugvox_internal from public, anon, authenticated;
create function trugvox_internal.audit_complaint() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is not null then
    insert into public.audit_events(complaint_id,actor,version,event)
      values(new.id,auth.uid(),new.version,tg_op);
  end if;
  return new;
end $$;
revoke all on function trugvox_internal.audit_complaint() from public, anon, authenticated;
drop trigger audit_complaint on public.complaints;
create trigger audit_complaint after insert or update on public.complaints
  for each row execute function trugvox_internal.audit_complaint();
revoke insert on public.audit_events from public, anon, authenticated;
revoke usage on sequence public.audit_events_id_seq from public, anon, authenticated;

create function public.trugvox_review_complaint(p_id uuid,p_expected_version integer,p_review jsonb)
returns integer language plpgsql security invoker set search_path = '' as $$
declare revision integer;
begin
  if jsonb_typeof(p_review) is distinct from 'object' then
    raise sqlstate 'PT422' using message='Review must be a JSON object';
  end if;
  update public.complaints set human_review=p_review where id=p_id and version=p_expected_version
    returning version into revision;
  if not found then raise sqlstate 'PT409' using message='Review revision conflict or record unavailable'; end if;
  return revision;
end $$;
revoke all on function public.trugvox_review_complaint(uuid,integer,jsonb) from public, anon;
grant execute on function public.trugvox_review_complaint(uuid,integer,jsonb) to authenticated;

create function trugvox_internal.emit_workspace_signal() returns trigger
language plpgsql security definer set search_path = '' as $$
declare c public.complaints; restricted boolean;
begin
  if tg_table_name='regional_reports' then
    insert into public.workspace_signals(organization_id,region,sensitive_hr,resource)
      values(new.organization_id,new.region,new.sensitive_hr,tg_table_name);
    return new;
  end if;
  if tg_table_name='complaints' then
    c:=new;
    if (tg_op='INSERT' and c.human_review is not null)
       or (tg_op='UPDATE' and c.human_review is distinct from old.human_review and c.human_review is not null) then
      insert into public.human_reviews(complaint_id,complaint_version,reviewer,decision)
        values(c.id,c.version,auth.uid(),c.human_review);
    end if;
    if nullif(c.payload->>'event_id','') is not null and c.payload->>'local_version' ~ '^[1-9][0-9]{0,8}$' then
      insert into public.sync_events(id,complaint_id,local_version,cloud_version)
        values(c.payload->>'event_id',c.id,(c.payload->>'local_version')::integer,c.version)
        on conflict(id) do nothing;
    end if;
  else
    select * into strict c from public.complaints where id=new.complaint_id;
  end if;
  restricted:=c.sensitive_hr or coalesce(c.human_review->>'department'='HR',false)
    or coalesce(c.payload->'local_review'->>'department'='HR',false);
  if tg_table_name='incidents' then restricted:=restricted or new.sensitive_hr; end if;
  insert into public.workspace_signals(organization_id,region,store_id,sensitive_hr,resource)
    values(c.organization_id,c.region,c.store_id,restricted,tg_table_name);
  return new;
end $$;
revoke all on function trugvox_internal.emit_workspace_signal() from public, anon, authenticated;
do $$
declare name text;
begin
  foreach name in array array['complaints','incidents','predictions','processing_jobs','regional_reports']
  loop
    execute format('create trigger workspace_signal after insert or update on public.%I
      for each row execute function trugvox_internal.emit_workspace_signal()',name);
  end loop;
end $$;

-- Publish only inserts from the scope-checked notification table.
do $$
begin
  if not exists(select 1 from pg_publication where pubname='supabase_realtime') then
    create publication supabase_realtime;
  end if;
  if not exists(select 1 from pg_publication_tables where pubname='supabase_realtime'
    and schemaname='public' and tablename='workspace_signals') then
    alter publication supabase_realtime add table public.workspace_signals;
  end if;
end $$;
commit;
