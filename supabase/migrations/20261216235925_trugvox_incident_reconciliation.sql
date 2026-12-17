begin;

create function trugvox_internal.reconcile_incident(p_event uuid,p_document jsonb)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
  actor uuid := auth.uid();
  target uuid := (p_document->>'id')::uuid;
  expected integer := (p_document->>'expected_cloud_version')::integer;
  current_incident public.incidents;
  source public.complaints;
  receipt trugvox_internal.workspace_receipts;
  change jsonb;
  restricted boolean;
begin
  if actor is null or target is null or p_event is null or expected is null or expected<1 then
    raise sqlstate 'PT403' using message='Incident reconciliation not authorized';
  end if;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(target::text,0));
  select * into current_incident from public.incidents where id=target for update;
  if not found or current_incident.organization_id is distinct from (p_document->>'organization_id')::uuid
      or current_incident.complaint_id is distinct from (p_document->>'complaint_id')::uuid then
    raise sqlstate 'PT403' using message='Incident reconciliation not authorized';
  end if;
  select * into strict source from public.complaints where id=current_incident.complaint_id for share;
  restricted := current_incident.sensitive_hr or source.sensitive_hr
    or coalesce(source.human_review->>'department'='HR',false)
    or coalesce(source.payload->'local_review'->>'department'='HR',false)
    or coalesce((p_document->>'sensitive_hr')::boolean,false)
    or coalesce(p_document->>'department'='HR',false);
  if not exists(select 1 from public.memberships m where m.user_id=actor and m.role='admin'
    and m.organization_id=current_incident.organization_id
    and (m.region is null or m.region=source.region) and (m.store_id is null or m.store_id=source.store_id)
    and (not restricted or m.hr_access)) then
    raise sqlstate 'PT403' using message='Incident reconciliation not authorized';
  end if;

  insert into trugvox_internal.workspace_receipts(event_id,kind,document)
    values(p_event,'incident_reconciliation',p_document) on conflict(event_id) do nothing;
  if not found then
    select * into receipt from trugvox_internal.workspace_receipts where event_id=p_event;
    if receipt.kind is distinct from 'incident_reconciliation' or receipt.document is distinct from p_document then
      raise sqlstate 'PT409' using message='Incident resolution event identity conflict';
    end if;
    return jsonb_build_object('event_id',p_event);
  end if;
  if current_incident.version<>expected then
    raise sqlstate 'PT409' using message='Incident cloud version changed';
  end if;
  if jsonb_typeof(p_document->'history') is distinct from 'array'
     or jsonb_array_length(p_document->'history')<>1 then
    raise sqlstate 'PT422' using message='A single appended incident event is required';
  end if;
  change := p_document->'history'->0;
  if nullif(btrim(change->>'note'),'') is null
     or change->>'state' is distinct from p_document->>'state'
     or change->>'department' is distinct from p_document->>'department' then
    raise sqlstate 'PT422' using message='Incident resolution event does not match desired state';
  end if;
  insert into public.incident_events(id,incident_id,actor,state,note,department,created_at)
    values((change->>'id')::uuid,target,actor,change->>'state',change->>'note',
           change->>'department',(change->>'created_at')::timestamptz)
    on conflict(id) do nothing;
  if not found then raise sqlstate 'PT409' using message='Incident history event already exists'; end if;
  update public.incidents set state=p_document->>'state',department=p_document->>'department',
    sensitive_hr=restricted,version=expected+1,updated_at=now() where id=target;
  return jsonb_build_object('event_id',p_event);
end $$;

revoke all on function trugvox_internal.reconcile_incident(uuid,jsonb) from public,anon,authenticated;
grant execute on function trugvox_internal.reconcile_incident(uuid,jsonb) to authenticated;
create function public.trugvox_reconcile_incident(p_event uuid,p_document jsonb)
returns jsonb language sql security invoker set search_path=''
begin atomic
  select trugvox_internal.reconcile_incident(p_event,p_document);
end;
revoke all on function public.trugvox_reconcile_incident(uuid,jsonb) from public,anon,authenticated;
grant execute on function public.trugvox_reconcile_incident(uuid,jsonb) to authenticated;
commit;
