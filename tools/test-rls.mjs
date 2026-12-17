import {PGlite} from '@electric-sql/pglite';
import {readFileSync,readdirSync} from 'node:fs';
import assert from 'node:assert/strict';
const db=new PGlite();
await db.exec(`create role anon; create role authenticated; create schema auth;
create table auth.users(id uuid primary key);
create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
grant usage on schema auth to authenticated; grant execute on function auth.uid() to authenticated;`);
const migration=readdirSync('supabase/migrations').find(n=>n.endsWith('_trugvox_foundation.sql'));
await db.exec(readFileSync('supabase/migrations/'+migration,'utf8'));
const org='00000000-0000-0000-0000-000000000001',other='00000000-0000-0000-0000-000000000002';
const user='10000000-0000-0000-0000-000000000001';
await db.exec(`insert into auth.users values('${user}'); insert into organizations values('${org}','Retail'),('${other}','Other');
insert into memberships values('20000000-0000-0000-0000-000000000001','${org}','${user}','reviewer','West','S1',false);
insert into complaints(id,organization_id,store_id,region,original_text,sensitive_hr) values
('30000000-0000-0000-0000-000000000001','${org}','S1','West','visible',false),
('30000000-0000-0000-0000-000000000002','${org}','S2','West','wrong store',false),
('30000000-0000-0000-0000-000000000003','${org}','S1','West','private HR',true),
('30000000-0000-0000-0000-000000000004','${other}','S1','West','wrong org',false);
set role authenticated; set request.jwt.claim.sub='${user}';`);
assert.equal((await db.query('select * from complaints')).rows.length,1);
assert.equal((await db.query('select * from memberships')).rows.length,1);
assert.equal((await db.query("update complaints set original_text='tampered' where store_id='S2' returning id")).rows.length,0);
const id='30000000-0000-0000-0000-000000000001';
const doc={organization_id:org,store_id:'S1',region:'West',original_text:'visible'};
await db.query('select trugvox_sync_complaint($1,1,$2)',[id,doc]);
await assert.rejects(()=>db.query('select trugvox_sync_complaint($1,1,$2)',[id,doc]),/Version conflict/);
await assert.rejects(()=>db.query('select trugvox_sync_complaint($1,2,$2)',[id,{...doc,original_text:'changed'}]),/immutable/);
await assert.rejects(()=>db.query("update complaints set original_text='changed' where id=$1",[id]),/immutable/);
assert.equal((await db.query('select * from audit_events')).rows.length,1);
await assert.rejects(()=>db.exec(`update memberships set hr_access=true`),/permission denied/);
await db.exec('reset role; set role anon');
await assert.rejects(()=>db.query('select * from complaints'),/permission denied/);
await db.exec('reset role');
const workspace=readdirSync('supabase/migrations').find(n=>n.endsWith('_trugvox_workspace_realtime.sql'));
await db.exec(readFileSync('supabase/migrations/'+workspace,'utf8'));
assert.equal((await db.query("select tablename from pg_publication_tables where pubname='supabase_realtime'")).rows[0].tablename,'workspace_signals');
assert.equal((await db.query('select count(*)::int as n from stores')).rows[0].n,3);
const hr='30000000-0000-0000-0000-000000000003';
const incident='40000000-0000-0000-0000-000000000001';
await db.exec(`
insert into profiles values('${user}','Reviewer',now());
insert into departments values('${org}','HR','Human Resources');
insert into model_versions(organization_id,id,manifest) values('${org}','test-only','{}');
insert into predictions(id,organization_id,complaint_id,model_version,issue_type_id,severity,actionable) values
('50000000-0000-0000-0000-000000000001','${org}','${id}','test-only','fixture','low',true),
('50000000-0000-0000-0000-000000000002','${org}','${hr}','test-only','fixture','low',true);
insert into incidents(id,organization_id,complaint_id,title,department,sensitive_hr,state)
 values('${incident}','${org}','${id}','Restricted incident','HR',true,'DETECTED');
insert into evidence_references(id,complaint_id,incident_id,kind,reference)
 values('60000000-0000-0000-0000-000000000001','${id}','${incident}','text_span','{"start":0,"end":1}');
insert into regional_reports(id,organization_id,region,period_start,period_end,format)
 values('70000000-0000-0000-0000-000000000001','${org}','West','2026-12-01','2026-12-07','pdf');
set role authenticated; set request.jwt.claim.sub='${user}';
`);
assert.equal((await db.query('select code from stores')).rows.map(r=>r.code).join(), 'S1');
assert.equal((await db.query('select code from regions')).rows.map(r=>r.code).join(), 'West');
assert.equal((await db.query('select display_name from profiles')).rows[0].display_name,'Reviewer');
assert.equal((await db.query('select issue_type_id from predictions')).rows.length,1);
for (const table of ['incidents','evidence_references','departments','regional_reports']) {
  assert.equal((await db.query('select * from '+table)).rows.length,0,table);
}
await db.query('select trugvox_sync_complaint($1,2,$2)',[id,{...doc,event_id:'test-event',local_version:1}]);
assert.equal((await db.query('select id from sync_events')).rows[0].id,'test-event');
assert.equal((await db.query('select trugvox_review_complaint($1,3,$2) as version',[id,{department:'Digital'}])).rows[0].version,4);
await assert.rejects(()=>db.query('select trugvox_review_complaint($1,3,$2)',[id,{department:'Digital'}]),/Review revision conflict/);
assert.equal((await db.query('select complaint_version from human_reviews')).rows[0].complaint_version,4);
await assert.rejects(()=>db.query("update complaints set human_review='{\"department\":\"HR\"}' where id=$1",[id]),/row-level security|check constraint/);
assert.deepEqual((await db.query('select resource from workspace_signals order by id')).rows.map(r=>r.resource),
 ['predictions','complaints','complaints']);
await assert.rejects(()=>db.query('delete from workspace_signals'),/permission denied/);
await assert.rejects(()=>db.query('delete from human_reviews'),/permission denied/);
await assert.rejects(()=>db.query("insert into audit_events(complaint_id,actor,version,event) values($1,$2,4,'forged')",[id,user]),/permission denied/);
const fresh='30000000-0000-0000-0000-000000000005';
assert.equal((await db.query("select trugvox_sync_complaint($1,0,$2)->>'version' as version",
  [fresh,{...doc,event_id:'fresh-event',local_version:1}])).rows[0].version,'1');
await assert.rejects(()=>db.query('select trugvox_sync_complaint($1,0,$2)',
  ['30000000-0000-0000-0000-000000000006',{...doc,store_id:'missing'}]),/row-level security|foreign key/);
await db.exec('reset role');
const writesMigration=readdirSync('supabase/migrations').find(n=>n.endsWith('_trugvox_workspace_writes.sql'));
await db.exec(readFileSync('supabase/migrations/'+writesMigration,'utf8'));
const workspaceAdmin='10000000-0000-0000-0000-000000000002';
await db.exec(`insert into auth.users values('${workspaceAdmin}');
  insert into memberships values('20000000-0000-0000-0000-000000000002','${org}','${workspaceAdmin}','admin','West',null,false);
  insert into departments values('${org}','Digital','Digital');
  set role authenticated; set request.jwt.claim.sub='${user}';`);
const uid = n => '88000000-0000-0000-0000-'+String(n).padStart(12,'0');
const write = (event,kind,body) => db.query('select trugvox_write_workspace($1,$2,$3) as receipt',[uid(event),kind,body]);
const item = (n,state) => ({id:uid(n),state,department:'Digital',note:'Fixture',created_at:'2026-12-16T00:00:00Z'});
const issue = {id:uid(1),organization_id:org,complaint_id:id,title:'Fixture case',
  department:'Digital',state:'DETECTED',version:1,history:[item(2,'DETECTED')]};
assert.equal((await write(3,'incident',issue)).rows[0].receipt.event_id,uid(3));
await write(3,'incident',issue);
await assert.rejects(()=>write(3,'incident',{...issue,title:'Changed replay'}),/event identity conflict/);
await assert.rejects(()=>write(4,'incident',{...issue,version:3,history:[...issue.history,item(5,'ASSIGNED'),item(6,'ACKNOWLEDGED')]}),/revision conflict/);
await write(4,'incident',{...issue,version:2,state:'ASSIGNED',history:[...issue.history,item(5,'ASSIGNED')]});
assert.equal((await db.query('select state from incidents where id=$1',[uid(1)])).rows[0].state,'ASSIGNED');
assert.equal((await db.query('select * from incident_events where incident_id=$1',[uid(1)])).rows.length,2);
const prediction={id:uid(7),organization_id:org,complaint_id:id,model_version:'test-only',
  issue_type_id:'fixture',severity:'low',actionable:true,confidence:.8,evidence:[{start:0,end:3,quote:'vis'}]};
await assert.rejects(()=>write(8,'prediction',{...prediction,evidence:[{start:0,end:3,quote:'no'}]}),/differs from original/);
await write(8,'prediction',prediction);
await write(8,'prediction',prediction);
await assert.rejects(()=>write(9,'prediction',{...prediction,id:uid(9),complaint_id:hr}),/not authorized/);
assert.equal((await db.query('select evidence from predictions where id=$1',[uid(7)])).rows[0].evidence[0].quote,'vis');
const report={id:uid(10),organization_id:org,region:'West',period_start:'2026-12-01',
  period_end:'2026-12-07',summary:{total:2,reviewed:1,incidents:1,text:'omit'}};
await assert.rejects(()=>write(11,'report',report),/not authorized/);
await db.exec(`set request.jwt.claim.sub='${workspaceAdmin}';`);
await write(11,'report',report);
assert.deepEqual((await db.query('select summary from regional_reports where id=$1',[uid(10)])).rows[0].summary,
  {total:2,reviewed:1,incidents:1});
await db.exec('reset role');
const reconciliationMigration=readdirSync('supabase/migrations').find(n=>n.endsWith('_trugvox_incident_reconciliation.sql'));
await db.exec(readFileSync('supabase/migrations/'+reconciliationMigration,'utf8'));
await db.exec(`set role authenticated; set request.jwt.claim.sub='${user}';`);
const correction={...issue,expected_cloud_version:2,state:'INVESTIGATING',history:[item(13,'INVESTIGATING')]};
const reconcile=(event,body)=>db.query('select trugvox_reconcile_incident($1,$2) as receipt',[uid(event),body]);
await assert.rejects(()=>reconcile(14,correction),/not authorized/);
await db.exec(`set request.jwt.claim.sub='${workspaceAdmin}';`);
await assert.rejects(()=>reconcile(14,{...correction,expected_cloud_version:1}),/version changed/);
assert.equal((await reconcile(14,correction)).rows[0].receipt.event_id,uid(14));
await reconcile(14,correction);
await assert.rejects(()=>reconcile(14,{...correction,expected_cloud_version:3}),/identity conflict/);
const incidentAfter=(await db.query('select state,version from incidents where id=$1',[uid(1)])).rows[0];
assert.deepEqual(incidentAfter,{state:'INVESTIGATING',version:3});
const historyAfter=(await db.query('select state from incident_events where incident_id=$1 order by id',[uid(1)])).rows;
assert.deepEqual(historyAfter.map(e=>e.state),['DETECTED','ASSIGNED','INVESTIGATING']);
await assert.rejects(()=>reconcile(15,{...correction,expected_cloud_version:3,sensitive_hr:true}),/not authorized/);
await db.exec('reset role; set role anon');
await assert.rejects(()=>db.query('select * from workspace_signals'),/permission denied/);
await assert.rejects(()=>write(12,'report',report),/permission denied/);
await assert.rejects(()=>reconcile(15,correction),/permission denied/);
await db.exec('reset role');
const sourcesMigration=readdirSync('supabase/migrations').find(n=>n.endsWith('_trugvox_cloud_evidence_sources.sql'));
await db.exec(readFileSync('supabase/migrations/'+sourcesMigration,'utf8'));
await db.exec(`set role authenticated; set request.jwt.claim.sub='${workspaceAdmin}';`);
const unknownId=uid(31), callId=uid(32), callPrediction=uid(33), checksum='a'.repeat(64);
const noStore={...doc,store_id:null,event_id:'no-store',local_version:1};
await db.query('select trugvox_sync_complaint($1,0,$2)',[unknownId,noStore]);
assert.equal((await db.query('select store_id from complaints where id=$1',[unknownId])).rows[0].store_id,null);
await assert.rejects(()=>db.query("update complaints set store_id='S1' where id=$1",[unknownId]),/immutable/);
const call={...doc,original_text:'',audio_checksum:checksum,event_id:'call-audio',local_version:1};
await db.query('select trugvox_sync_complaint($1,0,$2)',[callId,call]);
const transcriptPrediction={...prediction,id:callPrediction,complaint_id:callId,
  evidence_source:'generated_transcript',evidence_audio_sha256:checksum,source_complaint_version:2,
  evidence:[{start:0,end:5,quote:'Hello'}]};
await assert.rejects(()=>write(34,'prediction',transcriptPrediction),/transcript evidence has not arrived/);
const withTranscript={...call,transcript:{text:'Hello there'},event_id:'call-transcribed',local_version:2};
await db.query('select trugvox_sync_complaint($1,1,$2)',[callId,withTranscript]);
await assert.rejects(()=>write(34,'prediction',{...transcriptPrediction,
  evidence:[{start:0,end:5,quote:'World'}]}),/differs from original/);
await write(34,'prediction',transcriptPrediction);
assert.equal((await db.query('select evidence_source from predictions where id=$1',[callPrediction])).rows[0].evidence_source,'generated_transcript');
await assert.rejects(()=>db.query('select trugvox_sync_complaint($1,2,$2)',
  [callId,{...withTranscript,transcript:{text:'Changing evidence'}}]),/immutable/);
await db.exec(`set request.jwt.claim.sub='${user}';`);
assert.equal((await db.query('select id from complaints where id=$1',[unknownId])).rows.length,0);
await db.close();
console.log('PASS: migrations, scoped writes, idempotency, incident reconciliation and preserved history verified in PGlite.');
