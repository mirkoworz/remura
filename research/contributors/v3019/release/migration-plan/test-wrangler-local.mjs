// Actual Wrangler local D1 test; no real accounts, no external network.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,mkdtempSync,mkdirSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {createFixtureV110} from '../../../fixture_v110_lab.mjs';
const root=resolve('research/contributors');
const plan=resolve('research/contributors/v3019/release/migration-plan/');
const cli=join(plan,'node_modules/.bin/wrangler');
const migration=readFileSync(join(root,'v3019/proposal-release-migration.sql'));
assert.equal(createHash('sha1').update('blob '+migration.length+'\0').update(migration).digest('hex'),'9d60a56fbb2bb111048c80bd4a8438f79ac9c0e8');
const dir=mkdtempSync(join(tmpdir(),'remura-local-d1-'));
const f=await createFixtureV110({write:false});
const env={PATH:process.env.PATH,HOME:process.env.HOME,CI:'true',WRANGLER_SEND_METRICS:'false',WRANGLER_LOG:'error'};
let checks=0;
function ok(v,msg){assert.ok(v,msg);checks++}
function run(args,{fail=false}={}){
 const r=spawnSync(cli,args,{cwd:dir,env,encoding:'utf8',timeout:30000,maxBuffer:4*1024*1024});
 if(r.error)throw r.error;
 if(fail){ok(r.status!==0,'expected rejection');return r;}
 if(r.status!==0)throw Error('local CLI failure '+args[1]+' '+r.stdout?.slice(-1800)+' '+r.stderr?.slice(-1800));
 return r;
}
const q=s=>{const r=run(['d1','execute','CONTRIBUTORS_DB','--local','--config',join(dir,'wrangler.json'),'--persist-to',join(dir,'state'),'--command',s,'--json']);return JSON.parse(r.stdout.trim())[0].results[0];};
const apply=(fail=false)=>run(['d1','migrations','apply','CONTRIBUTORS_DB','--local','--config',join(dir,'wrangler.json'),'--persist-to',join(dir,'state')],{fail});
const literal=v=>v===null?'NULL':typeof v==='number'||typeof v==='bigint'?String(v):"'"+String(v).replaceAll("'","''")+"'";
try{
 for(const p of ['telegram-outbox-v3012.sql','telegram-publication-v3014.sql','continuous-catalog-v3018-inactive.sql'])f.db.exec(readFileSync(join(root,p),'utf8'));
 f.db.exec("UPDATE lab_level_catalog_v110 SET active=1 WHERE contract='CONTINUOUS'");
 f.flags({write:true});
 const schema=f.db.prepare("SELECT name,type,sql FROM sqlite_schema WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY rowid").all();
 let dump='';
 for(const t of schema.filter(x=>x.type==='table')){dump+=t.sql+';\n';}
 for(const t of schema.filter(x=>x.type==='table'))for(const row of f.db.prepare('SELECT * FROM "'+t.name+'"').all())dump+='INSERT INTO "'+t.name+'" VALUES('+Object.values(row).map(literal).join(',')+');\n';
 for(const t of schema.filter(x=>x.type!=='table'))dump+=t.sql+';\n';
 mkdirSync(join(dir,'migrations'));
 writeFileSync(join(dir,'migrations','30191_remura_contributors.sql'),migration);
 writeFileSync(join(dir,'fixture.sql'),dump);
 writeFileSync(join(dir,'wrangler.json'),JSON.stringify({name:'remura-synthetic-local',compatibility_date:'2026-11-28',d1_databases:[{binding:'CONTRIBUTORS_DB',database_name:'remura-synthetic-local',database_id:'00000000-0000-4000-8000-000000000001',migrations_dir:'migrations'}]}));
 const installed=JSON.parse(readFileSync(join(plan,'node_modules/wrangler/package.json'),'utf8'));
 ok(installed.version==='4.161.0','pinned installed Wrangler package');
 const version=run(['--version']);
 console.log('REMURA_WRANGLER_VERSION_OUTPUT='+JSON.stringify({stdout:version.stdout.slice(-1000),stderr:version.stderr.slice(-1000)}));
 ok(/\b4\.161\.0\b/.test(version.stdout+'\n'+version.stderr),'pinned Wrangler CLI output');
 run(['d1','execute','CONTRIBUTORS_DB','--local','--config',join(dir,'wrangler.json'),'--persist-to',join(dir,'state'),'--file',join(dir,'fixture.sql'),'--yes']);
 ok(q('SELECT write_enabled AS wr FROM lab_state WHERE id=1').wr===1,'fixture write open');
 apply(true);
 ok(q("SELECT COUNT(*) AS n FROM sqlite_schema WHERE name LIKE '%v3019'").n===0,'atomic guard rollback');
 run(['d1','execute','CONTRIBUTORS_DB','--local','--config',join(dir,'wrangler.json'),'--persist-to',join(dir,'state'),'--command','UPDATE lab_state SET write_enabled=0 WHERE id=1','--yes']);
 apply();
 const r=q("SELECT (SELECT COUNT(*) FROM sqlite_schema WHERE type='table' AND name IN('lab_proposals_v3019','lab_proposal_outbox_v3019','lab_approval_policy_v3019','lab_proposal_admission_v3019','lab_proposal_decision_v3019','lab_policy_audit_v3019','lab_delivery_realm_v3019')) AS tables,(SELECT realm FROM lab_delivery_realm_v3019 WHERE id=1) AS realm,(SELECT mode FROM lab_approval_policy_v3019 WHERE id=1) AS mode,(SELECT write_enabled FROM lab_state WHERE id=1) AS wr,(SELECT enabled FROM lab_telegram_policy_v3012 WHERE id=1) AS tg,(SELECT COUNT(*) FROM lab_proposals_v3019) AS proposals,(SELECT COUNT(*) FROM lab_proposal_outbox_v3019) AS outbox");
 for(const [k,v] of Object.entries({tables:7,realm:'STAGING_CANDIDATE',mode:'AUTOMATIC',wr:0,tg:0,proposals:0,outbox:0}))ok(r[k]===v,k);
 ok(q("SELECT COUNT(*) AS n FROM d1_migrations WHERE name='30191_remura_contributors.sql'").n===1,'single history entry');
 console.log('REMURA_V30191_WRANGLER_LOCAL=PASS; CHECKS='+checks);
}finally{f.db.close();rmSync(dir,{recursive:true,force:true});}
