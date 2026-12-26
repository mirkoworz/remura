// R2-NEW.156 strict decoder for isolated QA, not deployed.
// Returns lexical tokens (including "null") and booleans. Never Number() on quotes.
export const ENCODING="stream-dict-prefix-v1";
export const MAX_WIRE=36000, MAX_ROWS=2048, MAX_TOKEN=64;
const TOKEN=/^(?:null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)$/;
const CODE=/^(?:0|[1-9a-z][0-9a-z]{0,2})$/;
const PREF=new Set([16,12,8,6,4]);
function exact(re,s){return typeof s==="string"&&re.exec(s)?.[0]===s;}
function un36(s){if(!exact(CODE,s))throw Error("base36 code");return Number.parseInt(s,36);}
function tokenOk(s){return typeof s==="string"&&s.length>0&&s.length<=MAX_TOKEN&&exact(TOKEN,s);}
export function decode(obj,expectedRows){
  if(obj===null||typeof obj!=="object"||Array.isArray(obj)||Object.keys(obj).sort().join(",")!=="encoding,rows"||obj.encoding!==ENCODING||typeof obj.rows!=="string")throw Error("codec shape");
  const stream=obj.rows;
  if(stream.length>MAX_WIRE||/[^\x00-\x7f]/.test(stream)||JSON.stringify(obj).length>MAX_WIRE)throw Error("wire limit");
  const lines=stream?stream.split(";"):[];
  if(lines.length>MAX_ROWS)throw Error("row limit");
  if(expectedRows!==undefined&&(!Number.isInteger(expectedRows)||expectedRows!==lines.length))throw Error("row count");
  const dictionary=[],seen=new Set(),prev=Array(6).fill(""),out=[];
  for(const line of lines){
    const cells=line.split(",");
    if(cells.length!==7||!["0","1","2","3"].includes(cells[6]))throw Error("row shape/mask");
    const row=[];
    for(let i=0;i<6;i++){
      const cell=cells[i],fresh=cell.startsWith("!")||cell.startsWith("~");
      let token;
      if(cell.startsWith("!"))token=cell.slice(1);
      else if(cell.startsWith("~")){
        const value=cell.slice(1),pos=value.indexOf(":");
        if(pos<0)throw Error("prefix shape");
        const n=un36(value.slice(0,pos));
        if(!PREF.has(n)||n>prev[i].length)throw Error("prefix bounds");
        token=prev[i].slice(0,n)+value.slice(pos+1);
      }else{
        const j=un36(cell);
        if(j>=dictionary.length)throw Error("unknown reference");
        token=dictionary[j];
      }
      if(fresh){
        if(!tokenOk(token)||seen.has(token)||dictionary.length>=MAX_ROWS*6)throw Error("new token");
        seen.add(token);dictionary.push(token);
      }
      row.push(token);prev[i]=token;
    }
    const mask=Number(cells[6]);out.push([...row,Boolean(mask&1),Boolean(mask&2)]);
  }
  return out;
}
