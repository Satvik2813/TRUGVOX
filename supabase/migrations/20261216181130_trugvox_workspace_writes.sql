begin;
alter table public.regional_reports add column summary jsonb;
alter table public.predictions add column evidence jsonb not null default '[]';
alter table public.incident_events add column department text;

create table trugvox_internal.workspace_receipts (
  event_id uuid primary key, kind text not null, document jsonb not null
);
alter table trugvox_internal.workspace_receipts enable row level security;
revoke all on trugvox_internal.workspace_receipts from public, anon, authenticated;

-- Only this entry point mutates normalized records. Authorize each write against current memberships.
create function trugvox_internal.write_workspace(p_event uuid,p_kind text,p_document jsonb)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
  actor uuid := auth.uid();
  org uuid := (p_document->>'organization_id')::uuid;
  target uuid := (p_document->>'id')::uuid;
  complaint uuid := (p_document->>'complaint_id')::uuid;
  revision integer := (p_document->>'version')::integer;
  region_scope text;
  store_scope text;
  restricted boolean := coalesce((p_document->>'sensitive_hr')::boolean,false);
  source public.complaints;
  existing public.incidents;
  previous trugvox_internal.workspace_receipts;
  item jsonb;
  span_start integer;
  span_end integer;
begin
  if actor is null or org is null or target is null or p_event is null
     or p_kind is null or p_kind not in ('incident','prediction','report') then
    raise sqlstate 'PT403' using message='Workspace write not authorized';
  end if;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(target::text,0));
  if p_kind='report' then
    region_scope := p_document->>'region';
  else
    select * into source from public.complaints where id=complaint and organization_id=org for share;
    if not found then raise sqlstate 'PT403' using message='Workspace write not authorized'; end if;
    region_scope := source.region;
    store_scope := source.store_id;
    restricted := restricted or source.sensitive_hr
      or coalesce(source.human_review->>'department'='HR',false)
      or coalesce(source.payload->'local_review'->>'department'='HR',false);
    if p_kind='incident' then
      select * into existing from public.incidents where id=target for update;
      if found and (existing.organization_id<>org or existing.complaint_id<>complaint) then
        raise sqlstate 'PT403' using message='Workspace write not authorized';
      end if;
      restricted := restricted or coalesce(existing.sensitive_hr,false)
        or coalesce(p_document->>'department'='HR',false)
        or exists(select 1 from jsonb_array_elements(p_document->'history') e where e->>'department'='HR');
    end if;
  end if;
  if not exists (
    select 1 from public.memberships m where m.user_id=actor and m.organization_id=org
      and m.role in ('reviewer','admin') and (m.region is null or m.region=region_scope)
      and (m.store_id is null or m.store_id=store_scope) and (not restricted or m.hr_access)
  ) then raise sqlstate 'PT403' using message='Workspace write not authorized'; end if;

  insert into trugvox_internal.workspace_receipts(event_id,kind,document) values(p_event,p_kind,p_document)
    on conflict(event_id) do nothing;
  if not found then
    select * into previous from trugvox_internal.workspace_receipts where event_id=p_event;
    if previous.kind is distinct from p_kind or previous.document is distinct from p_document then
      raise sqlstate 'PT409' using message='Workspace event identity conflict';
    end if;
    return jsonb_build_object('event_id',p_event);
  end if;

  if p_kind='incident' then
    if revision is null or revision<1 or jsonb_typeof(p_document->'history') is distinct from 'array'
       or jsonb_array_length(p_document->'history')<>revision then
      raise sqlstate 'PT422' using message='Complete incident history required';
    end if;
    if existing.id is not null then
      if existing.version<>revision-1 then raise sqlstate 'PT409' using message='Incident revision conflict'; end if;
      update public.incidents set state=p_document->>'state',department=p_document->>'department',
        sensitive_hr=restricted,version=revision,updated_at=now() where id=target;
    else
      insert into public.incidents(id,organization_id,complaint_id,title,department,state,sensitive_hr,version)
        values(target,org,complaint,p_document->>'title',p_document->>'department',p_document->>'state',restricted,revision);
    end if;
    for item in select value from jsonb_array_elements(p_document->'history') loop
      insert into public.incident_events(id,incident_id,actor,state,note,department,created_at)
        values((item->>'id')::uuid,target,actor,item->>'state',item->>'note',item->>'department',(item->>'created_at')::timestamptz)
        on conflict (id) do nothing;
      if not found and not exists(select 1 from public.incident_events e where e.id=(item->>'id')::uuid
        and e.incident_id=target and e.state=item->>'state' and e.note=item->>'note'
        and e.department is not distinct from item->>'department'
        and e.created_at=(item->>'created_at')::timestamptz) then
        raise sqlstate 'PT409' using message='Incident history conflict';
      end if;
    end loop;
  elsif p_kind='prediction' then
    if jsonb_typeof(p_document->'evidence') is distinct from 'array' or jsonb_array_length(p_document->'evidence')=0 then
      raise sqlstate 'PT422' using message='Prediction evidence required';
    end if;
    for item in select value from jsonb_array_elements(p_document->'evidence') loop
      span_start := (item->>'start')::integer;
      span_end := (item->>'end')::integer;
      if span_start is null or span_end is null or span_start<0 or span_end<=span_start
        or span_end>char_length(source.original_text)
        or substring(source.original_text from span_start+1 for span_end-span_start) is distinct from item->>'quote' then
        raise sqlstate 'PT422' using message='Prediction evidence differs from original';
      end if;
    end loop;
    insert into public.predictions(id,organization_id,complaint_id,model_version,issue_type_id,severity,actionable,confidence,evidence)
      values(target,org,complaint,p_document->>'model_version',p_document->>'issue_type_id',p_document->>'severity',
        (p_document->>'actionable')::boolean,(p_document->>'confidence')::double precision,p_document->'evidence');
  else
    -- Regional publication sends only the aggregate counts, never the underlying feedback.
    insert into public.regional_reports(id,organization_id,region,period_start,period_end,format,sensitive_hr,summary)
      values(target,org,region_scope,(p_document->>'period_start')::date,(p_document->>'period_end')::date,
        'json',restricted,jsonb_build_object('total',(p_document->'summary'->>'total')::integer,
          'reviewed',(p_document->'summary'->>'reviewed')::integer,'incidents',(p_document->'summary'->>'incidents')::integer));
  end if;
  return jsonb_build_object('event_id',p_event);
end $$;
revoke all on function trugvox_internal.write_workspace(uuid,text,jsonb) from public, anon;
grant execute on function trugvox_internal.write_workspace(uuid,text,jsonb) to authenticated;
create function public.trugvox_write_workspace(p_event uuid,p_kind text,p_document jsonb)
returns jsonb language sql security invoker set search_path=''
begin atomic
  select trugvox_internal.write_workspace(p_event,p_kind,p_document);
end;
revoke all on function public.trugvox_write_workspace(uuid,text,jsonb) from public, anon;
grant execute on function public.trugvox_write_workspace(uuid,text,jsonb) to authenticated;
commit;
