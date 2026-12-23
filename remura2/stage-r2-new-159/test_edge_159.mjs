// R2-NEW.159 full-envelope parity and isolated D1 SQL simulation in Node.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {gunzipSync} from "node:zlib";
import {DatabaseSync} from "node:sqlite";
import {performance} from "node:perf_hooks";
import {checkWire,hash,SCHEMA,ERROR} from "./codec_edge_validator_159.mjs";
import {parseStrict} from "./strict_json_159.mjs";
import {makeHandler,SQL} from "./edge_ingest_159.mjs";
const enc=new TextEncoder(),b=s=>enc.encode(s),path=process.argv[2]??"./full-fixtures.jsonl.gz";
const fixture=readFileSync(path),fixtures=gunzipSync(fixture).toString("utf8").trimEnd().split("\n").map(x=>JSON.parse(x));
const start=performance.now();let rows=0,stream=0,legacy=0;
for(const f of fixtures){const actual=await checkWire(b(f.wire),f.expected.raw_sha);assert.deepEqual(actual,f.expected);rows+=actual.sent_rows;actual.encoding==="legacy"?legacy++:stream++;}
const parityMs=performance.now()-start;
const sample=fixtures.find(x=>x.expected.symbol==="OANDA:XAGUSD"),original=sample.wire,parsed=JSON.parse(original),close=sample.expected.close_ms;
const successes=[];async function test(name,fn){await fn();successes.push(name);}
const verify=async x=>checkWire(b(typeof x==="string"?x:JSON.stringify(x)));
const edit=(fn)=>{const x=JSON.parse(original);fn(x);return x;};
async function bad(name,x){await test(name,()=>assert.rejects(verify(x)));}
await bad("dup_top",original.replace('{"schema":','{"schema":"bad","schema":'));
await bad("dup_escaped",original.replace('{"schema":','{"\\u0073chema":"bad","schema":'));
await bad("old_schema",edit(x=>x.schema="remura.tv.flow.science.v3"));
await bad("wrong_version",edit(x=>x.snapshot.version="1.0.0-rc3.4"));
await bad("wrong_feed",edit(x=>x.snapshot.feed="FX"));
await bad("wrong_ticker",edit(x=>x.chart.ticker_standard="OANDA:XAUUSD"));
await bad("wrong_model",edit(x=>x.cvd.model="wrong"));
await bad("wrong_profile",edit(x=>x.configuration.profile="profile-2"));
await bad("wrong_session",edit(x=>x.clock.chart_session="extended"));
await bad("profile_trailing_newline",edit(x=>{x.snapshot.profile="profile-1\n";x.configuration.profile="profile-1\n";x.snapshot.event_id=x.snapshot.event_id.replace("|profile-1|","|profile-1\n|");}));
await bad("wrong_tf",edit(x=>x.snapshot.timeframe="1"));
await bad("wrong_status",edit(x=>x.footprint_detail.status="EMPTY"));
await bad("count_float",original.replace(/"sent_rows":(\d+)/,'"sent_rows":$1.0'));
await bad("count_max",edit(x=>{x.footprint_detail.sent_rows=2049;x.footprint_detail.total_rows=3000;}));
await bad("count_mismatch",edit(x=>x.footprint_detail.sent_rows--));
await bad("unknown_codec",edit(x=>x.footprint_detail.rows={encoding:"bad",rows:"a"}));
await bad("unknown_ref",edit(x=>{x.footprint_detail.sent_rows=1;x.footprint_detail.rows={encoding:"stream-dict-prefix-v1",rows:"a,a,a,a,a,a,0"};}));
await bad("bad_mask",edit(x=>{x.footprint_detail.sent_rows=1;x.footprint_detail.rows={encoding:"stream-dict-prefix-v1",rows:"!1,0,0,0,0,0,4"};}));
await bad("nonfinite_token",edit(x=>{x.footprint_detail.sent_rows=1;x.footprint_detail.rows={encoding:"stream-dict-prefix-v1",rows:"!1e999,0,0,0,0,0,0"};}));
await bad("quoted_numeric",edit(x=>{x.footprint_detail.sent_rows=1;x.footprint_detail.rows=[["1",2,3,4,5,6,true,false]];}));
await bad("zero_wrapper",edit(x=>{x.footprint_detail.sent_rows=0;x.footprint_detail.rows={encoding:"stream-dict-prefix-v1",rows:""};}));
await bad("trailing",original+"x");
await bad("limit_chars",original+" ".repeat(36001));
await test("bad_utf8",()=>assert.rejects(checkWire(new Uint8Array([0xff]))));
await test("digest_mismatch",()=>assert.rejects(checkWire(b(original),"0".repeat(64))));
await test("nesting_bound",()=>assert.throws(()=>parseStrict("[".repeat(65)+"0"+"]".repeat(65))));
await test("prototype_safe",()=>{const v=parseStrict('{"__proto__":1,"constructor":2}');assert.equal(Object.getPrototypeOf(v),null);assert.equal(v.__proto__.raw,"1");});
await test("legacy_lexemes",async()=>{
  const x=edit(x=>{x.footprint_detail.sent_rows=1;x.footprint_detail.rows=null;x.footprint_detail.status="PARTIAL_SIZE_LIMIT";});
  const row="[[-0.00,1e-10,null,1234567890123456789012345,0,1.000,true,false]]";
  // Do not assume property ordering in original fixture; use exact footprint_detail replacement.
  const fp=JSON.stringify(x.footprint_detail);
  const w=JSON.stringify(x).replace(fp,fp.replace('"rows":null','"rows":'+row));
  const result=await verify(w);assert.equal(result.row_sha,await hash(b(row)));assert.equal(result.encoding,"legacy");
});
await test("source_error_and_zero",async()=>{
  const s=parsed.snapshot;const v=await verify({schema:ERROR,reason:"CORE_SIZE_LIMIT",symbol:s.symbol,event_id:s.event_id,bar_close_ms:s.bar_close_ms});assert.equal(v.row_sha,null);assert.equal(v.missing_rows,null);
  const zero=edit(x=>{x.footprint_detail.sent_rows=0;x.footprint_detail.rows=null;x.footprint_detail.status="PARTIAL_SIZE_LIMIT";});
  assert.equal((await verify(zero)).row_sha,null);
});
await test("expanded_internal",async()=>{
  const x=edit(x=>{const f=x.footprint_detail;f.sent_rows=1900;f.total_rows=1900;f.status="COMPLETE_ARRAY";f.rows={encoding:"stream-dict-prefix-v1",rows:["!123456789.123456789,0,!-0.00,!1e-10,!null,0,1",...Array(1899).fill("0,0,1,2,3,0,1")].join(";")};});
  const wire=JSON.stringify(x),v=await verify(wire);assert.ok(wire.length<=36000&&v.row_bytes>36000);assert.equal(v.sent_rows,1900);
});
// Real SQLite executes exact candidate SQL via a tiny D1 API test facade, never cloud.
const db=new DatabaseSync(":memory:");db.exec(readFileSync(new URL("./candidate_queue_159.sql",import.meta.url),"utf8"));
let fail=false;
const binding={prepare(sql){return {bind(...args){const stmt=db.prepare(sql);return {
  async run(){if(fail)throw Error("injected");const v=stmt.run(...args);return {success:true,meta:{changes:Number(v.changes)}};},
  async first(){return stmt.get(...args)??null;},async all(){return {success:true,results:stmt.all(...args)}}};}};}};
const A="a".repeat(64),B="b".repeat(64),base="https://offline.invalid/v3/canary/codec1/xag";
let now=close+1000;const handler=makeHandler(()=>now),env={CODEC1_MODE:"XAG_RC35_CANARY_159",CODEC1_FROM_MS:String(close-1000),CODEC1_UNTIL_MS:String(close+360000-1000),CODEC1_INGEST_TOKEN:A,CODEC1_PULL_TOKEN:B,CODEC1_SPOOL:binding};
const post=(wire=original,token=A,ip="52.89.214.238",ct="application/json")=>new Request(base+"/ingest/"+token,{method:"POST",headers:{"CF-Connecting-IP":ip,"Content-Type":ct},body:wire});
const pull=(token=B)=>new Request(base+"/pull",{headers:{Authorization:"Bearer "+token}});
const ack=(sha,token=B)=>new Request(base+"/ack",{method:"POST",headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:JSON.stringify({sha})});
const status=async(r,e=env)=>(await handler(r,e)).status;
const count=()=>Number(db.prepare("SELECT count(*) n FROM codec1_xag_159").get().n);
await test("wrong_route",async()=>assert.equal(await status(new Request("https://offline.invalid/v3/production/pull")),404));
await test("bad_token",async()=>assert.equal(await status(post(original,B)),401));
await test("bad_ip",async()=>assert.equal(await status(post(original,A,"192.0.2.1")),401));
await test("wrong_content_type",async()=>assert.equal(await status(post(original,A,"52.89.214.238","text/plain")),415));
await test("bad_config",async()=>assert.equal(await status(post(),{...env,CODEC1_PULL_TOKEN:A}),503));
await test("malformed_env_token",async()=>assert.equal(await status(post(),{...env,CODEC1_INGEST_TOKEN:A+"\n"}),503));
await test("malformed_env_window",async()=>assert.equal(await status(post(),{...env,CODEC1_FROM_MS:env.CODEC1_FROM_MS+"\n"}),503));
await test("closed_window",async()=>{now=Number(env.CODEC1_UNTIL_MS);assert.equal(await status(post()),403);now=close+1000;});
await test("stale_bar",async()=>{now=close+120001;assert.equal(await status(post()),400);now=close+1000;});
await test("other_market_scope",async()=>{const f=fixtures.find(f=>f.expected.symbol!=="OANDA:XAGUSD");assert.equal(await status(post(f.wire)),400);});
await test("old_wire_rejected",async()=>assert.equal(await status(post(JSON.stringify(edit(x=>x.schema="remura.tv.flow.science.v3")))),400));
await test("db_failure_no_ack",async()=>{fail=true;assert.equal(await status(post()),503);assert.equal(count(),0);fail=false;});
await test("queued_then_duplicate",async()=>{assert.equal(await status(post()),201);assert.equal(await status(post()),200);assert.equal(count(),1);});
await test("pull_raw_exact",async()=>{const r=await handler(pull(),env);assert.equal(r.status,200);const j=await r.json();assert.equal(j.packets.length,1);assert.equal(j.packets[0].body,original);assert.equal(j.packets[0].sha,sample.expected.raw_sha);assert.equal(j.packets[0].row_sha,sample.expected.row_sha);assert.equal(await hash(b(j.packets[0].body)),sample.expected.raw_sha);});
await test("wrong_pull_token",async()=>assert.equal(await status(pull(A)),401));
await test("ack_bad_duplicate",async()=>assert.equal(await status(ack([sample.expected.raw_sha,sample.expected.raw_sha])),400));
await test("ack_sha_trailing_newline",async()=>assert.equal(await status(ack([sample.expected.raw_sha+"\n"])),400));
await test("stored_digest_conflict",async()=>{db.prepare("UPDATE codec1_xag_159 SET body=? WHERE sha=?").run("bad",sample.expected.raw_sha);assert.equal(await status(post()),409);db.prepare("UPDATE codec1_xag_159 SET body=? WHERE sha=?").run(original,sample.expected.raw_sha);});
await test("ack_loss_and_retry",async()=>{assert.equal(await status(ack([sample.expected.raw_sha])),200);assert.equal(count(),0);assert.equal(await status(ack([sample.expected.raw_sha])),200);assert.equal(count(),0);});
await test("queue_cap_actual_sql",async()=>{
  for(let i=0;i<32;i++){const x=edit(x=>x.snapshot.sent_clock_ms+=i);assert.equal(await status(post(JSON.stringify(x))),201);}
  const x=edit(x=>x.snapshot.sent_clock_ms+=32);assert.equal(await status(post(JSON.stringify(x))),503);assert.equal(count(),32);
  const r=await handler(pull(),env),j=await r.json();assert.equal(j.packets.length,4);assert.equal(await status(ack(j.packets.map(p=>p.sha))),200);assert.equal(count(),28);
});
await test("grace_retains_queue",async()=>{now=Number(env.CODEC1_UNTIL_MS)+3600000;assert.equal(await status(pull()),403);assert.equal(count(),28);});
db.close();
console.log(JSON.stringify({fixture_sha:await hash(fixture),packets:fixtures.length,rows,stream,legacy,parity_ms:Math.round(parityMs),tests:successes.length,passed:successes,scope:"Node WebCrypto + actual SQLite SQL via D1 facade; no Cloudflare deployment"}));
