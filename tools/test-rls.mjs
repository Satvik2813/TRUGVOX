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
await db.close();
console.log('PASS: migration executes; store/org/HR isolation, no privilege escalation, CAS conflicts and anonymous denial verified in PGlite. Hosted Supabase validation remains pending.');
