import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const raw=readFileSync(new URL('./package-lock.json',import.meta.url));
const lock=JSON.parse(raw);
assert.equal(lock.lockfileVersion,3);
assert.equal(lock.packages[''].dependencies.wrangler,'4.161.0');
assert.equal(lock.packages['node_modules/wrangler'].version,'4.161.0');
let count=0;
for(const [name,p] of Object.entries(lock.packages)){
 if(!name)continue;
 assert.ok(name.startsWith('node_modules/'));
 assert.equal(p.link,undefined);
 assert.ok(/^https:\/\/registry\.npmjs\.org\/[^?#]+\.tgz$/.test(p.resolved),name);
 assert.ok(/^sha512-[A-Za-z0-9+/]+=*$/.test(p.integrity),name);
 count++;
}
assert.ok(count>10);
console.log('REMURA_LOCK_PACKAGES='+count);
console.log('REMURA_LOCK_SHA256='+createHash('sha256').update(raw).digest('hex'));
if(process.argv.includes('--emit')){const b64=raw.toString('base64');for(let i=0;i<b64.length;i+=3000)console.log('REMURA_LOCK_CHUNK '+String(i/3000).padStart(4,'0')+' '+b64.slice(i,i+3000));console.log('REMURA_LOCK_END='+Math.ceil(b64.length/3000));}
