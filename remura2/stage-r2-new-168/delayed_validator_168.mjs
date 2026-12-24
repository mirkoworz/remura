// R2-NEW.168 exact delayed QA body validation, no provider/refetch certification.
// Reuse lexical parser and hash implementation already validated in .159.
import {parseStrict,Num,intLex,obj} from "../stage-r2-new-159/strict_json_159.mjs";
import {hash} from "../stage-r2-new-159/codec_edge_validator_159.mjs";
export const MAX_BODY=4096,MODE="XAG_DELAYED_CANARY_168";
export const LANES=["154B","152"];
export const GRACE=3600000;
const fr=946684800000,to=4102444800000;
export const need=(x,msg="contract")=>{if(!x)throw Error(msg);};
export const epoch=n=>Number.isSafeInteger(n)&&n>=fr&&n<to;
export const validWindow=(lo,hi)=>epoch(lo)&&epoch(hi)&&hi>lo&&hi-lo<=3600000;
export const hex64=s=>typeof s==="string"&&s.length===64&&/^[a-f0-9]{64}$/.test(s);
function clock(x){need(intLex(x),"integer_clock");const n=Number(x.raw);need(epoch(n),"epoch");return n;}
function keys(x,ks){return obj(x)&&Object.keys(x).length===ks.length&&ks.every(k=>Object.hasOwn(x,k));}
// Uniform exact decimal scale 1e-40. Same 64 coefficient digits, exponent
// -40..40 bounds as .164 Decimal validation; no binary float price comparisons.
function decimal(x){
  need(x instanceof Num&&x.raw.length<=128,"numeric");
  const m=/^(-?)([0-9]+)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?$/.exec(x.raw);
  need(m,"numeric_lexeme");
  const tail=m[3]??"",coeff=(m[2]+tail).replace(/^0+/,"")||"0";
  const exponent=Number(m[4]??0)-tail.length;
  need(coeff.length<=64&&Number.isSafeInteger(exponent)&&exponent>=-40&&exponent<=40,"numeric_bound");
  return BigInt((m[1]||"")+coeff)*10n**BigInt(exponent+40);
}
function candle(x){
  need(Array.isArray(x)&&x.length===5,"candle_shape");
  const [o,h,l,c,v]=x.map(decimal);
  need(l<=o&&o<=h&&l<=c&&c<=h&&v>=0n,"candle_values");
}
export async function checkDelayed(raw,lane,lo,hi,received){
  need(raw instanceof Uint8Array&&raw.length>0&&raw.length<=MAX_BODY,"body_size");
  need(LANES.includes(lane)&&validWindow(lo,hi)&&epoch(received),"scope");
  const body=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(raw);
  const x=parseStrict(body),shift=lane==="154B",chart=shift?"m5_previous_chart":"m5",timing=shift?"first_next_m1_ms":"capture_close_ms";
  need(keys(x,["schema","symbol","session","bar_open_ms","bar_close_ms","observed_ms","mintick","contiguous","m1",chart,timing]),"schema_fields");
  need(x.schema===(shift?"remura.qa.m5shift.reconcile.v1":"remura.qa.m1.reconcile.v1")&&
       x.symbol==="OANDA:XAGUSD"&&x.session==="regular"&&x.contiguous===true&&
       decimal(x.mintick)===10n**35n,"lane_identity");
  const open=clock(x.bar_open_ms),close=clock(x.bar_close_ms),source=clock(x.observed_ms),t=clock(x[timing]);
  need(open%300000===0&&close-open===300000&&lo<=close&&close<hi,"interval");
  need(source-close>=60000&&source-close<=240000&&source<=received&&received-source<=120000&&received<hi+GRACE,"observation_clock");
  need(t===(shift?close:close+60000),"successor_identity");
  candle(x[chart]);need(Array.isArray(x.m1)&&x.m1.length===5,"M1_count");
  for(let i=0;i<5;i++){
    const r=x.m1[i];
    need(Array.isArray(r)&&r.length===7&&clock(r[0])===open+i*60000&&clock(r[1])===open+(i+1)*60000,"M1_identity");
    candle(r.slice(2));
  }
  return {body,sha:await hash(raw),raw_bytes:raw.length,lane,received_ms:received,close_ms:close,source_ms:source};
}
