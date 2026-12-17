begin;
alter table public.complaints alter column store_id drop not null, alter column region drop not null;
alter table public.complaints add constraint complaint_region_directory foreign key (organization_id,region)
  references public.regions(organization_id,code);
alter table public.complaints add constraint complaint_store_requires_region check (store_id is null or region is not null);

alter table public.predictions
  add column evidence_source text not null default 'original_text',
  add column evidence_audio_sha256 text,
  add constraint prediction_source_type check (
    (evidence_source='original_text' and evidence_audio_sha256 is null)
    or (evidence_source='generated_transcript' and evidence_audio_sha256 is not null and evidence_audio_sha256 ~ '^[0-9a-f]{64}$'));

create or replace function public.trugvox_preserve_evidence() returns trigger language plpgsql security invoker
set search_path='' as $$
begin
  if new.id is distinct from old.id
    or new.organization_id is distinct from old.organization_id
    or new.store_id is distinct from old.store_id
    or new.region is distinct from old.region
    or new.original_text is distinct from old.original_text
    or new.sensitive_hr is distinct from old.sensitive_hr then
    raise exception 'Original evidence and scope are immutable';
  end if;
  if (old.payload->>'audio_checksum' is not null and
      new.payload->>'audio_checksum' is distinct from old.payload->>'audio_checksum')
    or (jsonb_typeof(old.payload->'transcript')='object' and
      new.payload->'transcript' is distinct from old.payload->'transcript') then
    raise exception 'Stored recording checksum and transcript are immutable';
  end if;
  if new.version=old.version then new.version=old.version+1;
  elsif new.version<>old.version+1 then raise exception 'Invalid version increment'; end if;
  new.updated_at=now();
  return new;
end $$;

create or replace function trugvox_internal.write_workspace(p_event uuid,p_kind text,p_document jsonb)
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
  evidence_source text := coalesce(p_document->>'evidence_source','original_text');
  evidence_text text;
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
    if evidence_source='generated_transcript' then
      evidence_text := source.payload->'transcript'->>'text';
      if nullif(trim(evidence_text),'') is null
        or source.payload->>'audio_checksum' is null
        or source.payload->>'audio_checksum' is distinct from p_document->>'evidence_audio_sha256'
        or source.payload->>'local_version' is null
        or (source.payload->>'local_version')::integer < coalesce((p_document->>'source_complaint_version')::integer,1) then
        raise sqlstate 'PT409' using message='Cloud transcript evidence has not arrived';
      end if;
    elsif evidence_source='original_text' then
      evidence_text := source.original_text;
    else
      raise sqlstate 'PT422' using message='Unknown prediction evidence source';
    end if;
    if p_document->>'owner_department' = 'HR' and not source.sensitive_hr then
      raise sqlstate 'PT403' using message='HR predictions require restricted complaint evidence';
    end if;
    if jsonb_typeof(p_document->'evidence') is distinct from 'array' or jsonb_array_length(p_document->'evidence')=0 then
      raise sqlstate 'PT422' using message='Prediction evidence required';
    end if;
    for item in select value from jsonb_array_elements(p_document->'evidence') loop
      span_start := (item->>'start')::integer;
      span_end := (item->>'end')::integer;
      if span_start is null or span_end is null or span_start<0 or span_end<=span_start
        or span_end>char_length(evidence_text)
        or substring(evidence_text from span_start+1 for span_end-span_start) is distinct from item->>'quote' then
        raise sqlstate 'PT422' using message='Prediction evidence differs from original';
      end if;
    end loop;
    insert into public.predictions(id,organization_id,complaint_id,model_version,issue_type_id,severity,actionable,confidence,evidence,evidence_source,evidence_audio_sha256)
      values(target,org,complaint,p_document->>'model_version',p_document->>'issue_type_id',p_document->>'severity',
        (p_document->>'actionable')::boolean,(p_document->>'confidence')::double precision,p_document->'evidence',evidence_source,
        case when evidence_source='generated_transcript' then p_document->>'evidence_audio_sha256' end);
  else
    -- Regional publication sends only the aggregate counts, never the underlying feedback.
    insert into public.regional_reports(id,organization_id,region,period_start,period_end,format,sensitive_hr,summary)
      values(target,org,region_scope,(p_document->>'period_start')::date,(p_document->>'period_end')::date,
        'json',restricted,jsonb_build_object('total',(p_document->'summary'->>'total')::integer,
          'reviewed',(p_document->'summary'->>'reviewed')::integer,'incidents',(p_document->'summary'->>'incidents')::integer));
  end if;
  return jsonb_build_object('event_id',p_event);
end $$;
commit;
