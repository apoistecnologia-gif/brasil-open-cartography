// BHO780: isolated CNES gateway candidate; no listener or deployment.
import {spawn} from 'node:child_process';
import {createHash} from 'node:crypto';
import {createReadStream} from 'node:fs';
import {lstat,realpath} from 'node:fs/promises';
import {isAbsolute} from 'node:path';
const SOURCE='CNES_DATASUS_V1';
const SOURCE_URL='https://dadosabertos.saude.gov.br/dataset/cnes-cadastro-nacional-de-estabelecimentos-de-saude';
const ROUTE='/maps/v3/cnes/search';
const plain=(s,n)=>typeof s==='string'&&s.length<=n&&!/[\p{C}]/u.test(s);
const coord=(s,min,max)=>typeof s==='string'&&s.length<=128&&/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(s.trim())&&Number.isFinite(Number(s))&&Number(s)>=min&&Number(s)<=max;
const fields=['place_id','source','source_url','cnes','cnes_original','municipality','name','category_code','street','number','district','postcode','latitude_original','longitude_original','match_evidence','cadastral_status_verified','territorial_verified','candidate','eligible_for_ride','requires_confirmation'];
function validRows(rows,municipality,limit){
 if(!Array.isArray(rows)||rows.length>limit)return false;
 const ids=new Set();
 for(const row of rows){
  if(!row||typeof row!=='object'||Array.isArray(row)||Object.keys(row).length!==fields.length||!fields.every(k=>Object.hasOwn(row,k)))return false;
  if(row.source!==SOURCE||row.source_url!==SOURCE_URL||row.municipality!==municipality||typeof row.cnes!=='string'||!/^\d{7}$/.test(row.cnes)||typeof row.cnes_original!=='string'||!/^\d{1,7}$/.test(row.cnes_original)||row.cnes_original.padStart(7,'0')!==row.cnes||row.place_id!=='cnes:'+row.cnes||ids.has(row.place_id))return false;
  if(!plain(row.name,300)||!row.name.trim()||!['category_code','street','number','district','postcode'].every(k=>row[k]===null||plain(row[k],1024))||!coord(row.latitude_original,-34,6)||!coord(row.longitude_original,-74,-28)||!['verified_alias','source_name'].includes(row.match_evidence))return false;
  if(row.candidate!==true||row.eligible_for_ride!==false||row.requires_confirmation!==true||row.territorial_verified!==false||row.cadastral_status_verified!==false)return false;
  ids.add(row.place_id);
 }
 return Buffer.byteLength(JSON.stringify(rows))<=65536;
}
const stamp=s=>[s.dev,s.ino,s.size,s.mtimeNs,s.ctimeNs].join(':');
async function verifyFile(path,digest,max){
 if(!isAbsolute(path??'')||!/^[a-f0-9]{64}$/.test(digest??''))throw Error('configuration');
 const first=await lstat(path,{bigint:true});
 if(!first.isFile()||first.isSymbolicLink()||first.size<1n||first.size>BigInt(max))throw Error('artifact');
 if(await realpath(path)!==path)throw Error('canonical_path_required');
 const h=createHash('sha256');
 for await(const block of createReadStream(path))h.update(block);
 if(h.digest('hex')!==digest||stamp(await lstat(path,{bigint:true}))!==stamp(first))throw Error('artifact_digest');
 return async()=>{if(stamp(await lstat(path,{bigint:true}))!==stamp(first))throw Error('artifact_changed');};
}
// Deployment must use a trusted, read-only directory and a separately verified
// mounted volume. These checks alone do not make a writable host immutable.
export async function createCnesLookup({index,indexSha256,script,scriptSha256,python='/usr/bin/python3',timeoutMs=2200}={}){
 if(!isAbsolute(python)||!Number.isInteger(timeoutMs)||timeoutMs<100||timeoutMs>2500)throw Error('configuration');
 const checkIndex=await verifyFile(index,indexSha256,8*1024**3);
 const checkScript=await verifyFile(script,scriptSha256,1024**2);
 let active=0;
 return async (request,{signal}={})=>{
  if(active>=2||signal?.aborted)throw Error('unavailable');
  active++;
  try{
   await Promise.all([checkIndex(),checkScript()]);
   const rows=await new Promise((resolve,reject)=>{
    if(signal?.aborted){reject(Error('unavailable'));return;}
    const child=spawn(python,['-I','-B',script,index],{stdio:['pipe','pipe','ignore'],env:{PATH:'/usr/bin:/bin',LANG:'C.UTF-8'}});
    let failed=false,bytes=0;const chunks=[];
    const abort=()=>{failed=true;child.kill('SIGKILL');};
    const timer=setTimeout(abort,timeoutMs);
    signal?.addEventListener('abort',abort,{once:true});
    child.on('error',()=>{failed=true;});
    child.stdin.on('error',abort);
    child.stdout.on('data',chunk=>{bytes+=chunk.length;if(bytes>65536)abort();else if(!failed)chunks.push(chunk);});
    child.once('close',code=>{
     clearTimeout(timer);signal?.removeEventListener('abort',abort);
     if(failed||code!==0||signal?.aborted){reject(Error('unavailable'));return;}
     try{resolve(JSON.parse(Buffer.concat(chunks).toString('utf8')));}catch{reject(Error('unavailable'));}
    });
    child.stdin.end(JSON.stringify(request));
    if(signal?.aborted)abort();
   });
   await Promise.all([checkIndex(),checkScript()]);
   if(!validRows(rows,request.municipality,request.limit)||signal?.aborted)throw Error('invalid_candidate');
   return rows;
  }finally{active--;}
 };
}
// authorize must be the existing trusted gateway verifier, not a token decoder.
export function createCnesHandler({authorize,lookup,allowedOrigins=[]}={}){
 if(typeof authorize!=='function'||typeof lookup!=='function'||!Array.isArray(allowedOrigins))throw Error('configuration');
 const origins=new Set(allowedOrigins);let active=0;
 return async req=>{
  const u=new URL(req.url),origin=req.headers.get('origin');
  const headers={'cache-control':'no-store','x-content-type-options':'nosniff','vary':'Origin'};
  const reply=(status,body)=>Response.json(body,{status,headers});
  if(u.pathname!==ROUTE)return reply(404,{error:'not_found'});
  if(origin&&!origins.has(origin))return reply(403,{error:'origin_denied'});
  if(origin)Object.assign(headers,{'access-control-allow-origin':origin,'access-control-allow-methods':'GET, OPTIONS','access-control-allow-headers':'authorization'});
  if(req.method==='OPTIONS')return origin&&req.headers.get('access-control-request-method')==='GET'&&req.headers.get('access-control-request-headers')?.toLowerCase().trim()==='authorization'?new Response(null,{status:204,headers}):reply(403,{error:'preflight_denied'});
  if(req.method!=='GET')return reply(405,{error:'method_not_allowed'});
  if(req.signal.aborted||req.body||u.href.length>1500||u.hash||u.username||u.password||req.headers.has('content-encoding'))return reply(400,{error:'invalid_request'});
  const p=u.searchParams,q=p.get('q'),municipality=p.get('municipality'),limit=p.get('limit')??'20';
  if([...p.keys()].some(k=>!['q','municipality','limit'].includes(k)||p.getAll(k).length!==1)||!plain(q,120)||q.trim().length<3||!/^\d{6}$/.test(municipality??'')||!/^(?:[1-9]|1[0-9]|20)$/.test(limit))return reply(400,{error:'invalid_query'});
  const token=req.headers.get('authorization')??'';
  if(token.length>4103||!/^Bearer [A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(token))return reply(401,{error:'unauthorized'});
  if(active>=4)return reply(503,{error:'busy'});
  active++;
  const signal=AbortSignal.any([req.signal,AbortSignal.timeout(4500)]);
  try{
   if(await authorize(token.slice(7),{signal})!==true||signal.aborted)return reply(401,{error:'unauthorized'});
   const rows=await lookup({q,municipality,limit:Number(limit)},{signal});
   if(signal.aborted||!validRows(rows,municipality,Number(limit)))return reply(502,{error:'invalid_candidate'});
   if(await authorize(token.slice(7),{signal})!==true||signal.aborted)return reply(401,{error:'unauthorized'});
   return reply(200,{source:SOURCE,candidate:true,rows});
  }catch{return reply(503,{error:'unavailable'});}finally{active--;}
 };
}
