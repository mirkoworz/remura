// R2-NEW.159 bounded JSON lexical parser. No eval, no duplicate keys.
export class Num { constructor(raw){this.raw=raw;} }
const ws=/[ \t\r\n]/;
const num=/-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/y;
export const intLex=x=>x instanceof Num&&/^-?(?:0|[1-9][0-9]*)$/.test(x.raw);
export const obj=x=>x!==null&&typeof x==="object"&&!Array.isArray(x)&&!(x instanceof Num);
export function parseStrict(text){
  if(typeof text!=="string"||[...text].length>36000)throw Error("text_limit");
  let i=0,nodes=0;
  const skip=()=>{while(i<text.length&&ws.test(text[i]))i++;};
  function str(){
    const at=i++;
    while(i<text.length){
      const ch=text[i++];
      if(ch==='"')return JSON.parse(text.slice(at,i));
      if(ch==="\\"){if(i>=text.length)throw Error("string_escape");i++;}
      else if(ch.charCodeAt(0)<32)throw Error("string_control");
    }throw Error("unterminated_string");
  }
  function value(depth){
    if(depth>64||++nodes>36000)throw Error("complexity");
    skip();const ch=text[i];
    if(ch==='"')return str();
    if(ch==="{"){
      i++;skip();const o=Object.create(null);
      if(text[i]==="}"){i++;return o;}
      while(true){
        skip();if(text[i]!=='"')throw Error("key");const k=str();
        if(Object.hasOwn(o,k))throw Error("duplicate_key");
        skip();if(text[i++]!==":")throw Error("colon");o[k]=value(depth+1);skip();
        const c=text[i++];if(c==="}")return o;if(c!==",")throw Error("object_separator");
      }
    }
    if(ch==="["){
      i++;skip();const a=[];if(text[i]==="]"){i++;return a;}
      while(true){a.push(value(depth+1));skip();const c=text[i++];if(c==="]")return a;if(c!==",")throw Error("array_separator");}
    }
    for(const [s,v] of [["null",null],["true",true],["false",false]])if(text.startsWith(s,i)){i+=s.length;return v;}
    num.lastIndex=i;const m=num.exec(text);
    if(!m)throw Error("value");i=num.lastIndex;const raw=m[0],x=new Num(raw);
    if(intLex(x)){if(raw.replace("-","").length>4300)throw Error("integer_bound");}
    else if(!Number.isFinite(Number(raw)))throw Error("nonfinite");
    return x;
  }
  const x=value(0);skip();if(i!==text.length)throw Error("trailing");return x;
}
