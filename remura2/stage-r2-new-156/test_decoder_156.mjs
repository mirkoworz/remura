import {decode,ENCODING,MAX_WIRE} from "./footprint_decoder_156.mjs";
import readline from "node:readline";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
const bad=["0,0,0,0,0,0,0","!1,!1,0,0,0,0,0","~g:2,!1,0,0,0,0,0","!1,0,0,0,0,0,4","!NaN,!1,0,0,0,0,0","!1,00,0,0,0,0,0","a".repeat(MAX_WIRE),"!1\n,0,0,0,0,0,0"];
for(const s of bad) assert.throws(()=>decode({encoding:ENCODING,rows:s}));
assert.throws(()=>decode({encoding:ENCODING,rows:"!1,0,0,0,0,0,0"},2));
let packets=0,rows=0;
for await(const line of readline.createInterface({input:process.stdin,crlfDelay:Infinity})){
  const p=JSON.parse(line),out=decode(p.obj,p.expected_count);
  assert.equal(createHash("sha256").update(JSON.stringify(out)).digest("hex"),p.expected_sha);
  packets++;rows+=out.length;
}
console.log(JSON.stringify({malformed_rejected:bad.length+1,packets,rows}));
