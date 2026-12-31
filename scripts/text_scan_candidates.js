const fs=require('fs'),vm=require('vm'),zlib=require('zlib');
const cfg=JSON.parse(fs.readFileSync(process.argv[3]||'/tmp/newfilter.json','utf8'));
function norm(t){t=(t||'').replace(/^[\x00-\x1f]+/,'').replace(/^x{2,}/i,''); return t.replace(/[\u0640\u064b-\u0652\u0670\u06d6-\u06ed]/g,'').replace(/[\u0623\u0625\u0622\u0671]/g,'\u0627').replace(/\u0649/g,'\u064a').replace(/\u0629/g,'\u0647').replace(/\s+/g,' ').trim().toLowerCase();}
const PAT=new RegExp(cfg.ar.map(k=>norm(k)).map(k=>k.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')+'|'+cfg.en,'i');
const FREE=cfg.free||[], WORDS=(cfg.words||[]).map(norm), EXC=cfg.exclude.map(norm);
function isChr(n0){const n=norm(n0); if(!n) return false; if(EXC.some(x=>n.indexOf(x)>=0)) return false;
 if(FREE.some(x=>n.indexOf(x)>=0)) return true; if(WORDS.some(w=>w===n||n.split(' ').indexOf(w)>=0)) return true; return PAT.test(n);}
// usage: node scripts/text_scan_candidates.js <candidates.json> <filter.json> [out.json]
// candidates.json: [{url,name,type,kind,path}]  (path = local downloaded file)
const ARG=process.argv.slice(2);
const CAND=ARG[0]||'/tmp/cands30.json', FILT=ARG[1]||'/tmp/newfilter.json', OUT=ARG[2]||'/tmp/read_scan.json';
const c=JSON.parse(fs.readFileSync(CAND,'utf8'));
const s=c.map(x=>({kind:x.kind||'other'}));
const out=[];
for(let i=0;i<c.length;i++){
  const x=c[i], o=s[i];
  const b=fs.readFileSync(x.path);
  if(b.slice(0,15).toString('latin1')==='SQLite format 3'||o.kind==='sqlite'||o.kind==='db15') { out.push({url:x.url,skip:'sqlite/db15 handled separately'}); continue; }
  let txt=b.toString('latin1');
  // if sdx with zlib payload, inflate
  if(b.slice(0,4).toString('latin1')==='CDX\x00'||b.slice(0,4).toString('latin1')==='SDX\x00'){
    for(let k=8;k<Math.min(b.length-100,0x200);k++){
      try{ txt=zlib.inflateSync(b.slice(k)).toString('utf8'); break; }catch(e){}
    }
  }
  const arNames=[...txt.matchAll(/[\u0600-\u06FF][\u0600-\u06FF\s\d\-\.]{2,30}/g)].map(m=>m[0].trim()).filter(s=>s.length>=3);
  const latNames=[...txt.matchAll(/[A-Za-z][A-Za-z0-9 \-\&\.\+]{3,30}/g)].map(m=>m[0].trim()).filter(s=>s.length>=4);
  const chr=[...arNames,...latNames].filter(isChr);
  out.push({url:x.url,name:x.name,type:x.type,kind:o.kind,arN:arNames.length,latN:latNames.length,chr:chr.length,chrNames:chr.slice(0,3),readable:(arNames.length+latNames.length)>=30});
}
fs.writeFileSync(OUT, JSON.stringify(out,null,1));
const readable=out.filter(o=>o.readable);
console.log('total', out.length, 'readable', readable.length);
console.log('readable clean', readable.filter(o=>o.chr===0).length, '| readable dirty', readable.filter(o=>o.chr>0).length);
console.log('not readable', out.filter(o=>o.readable===false).length);
const nr=out.filter(o=>o.readable===false);
const kinds={}; nr.forEach(o=>kinds[o.kind+':'+o.type]=(kinds[o.kind+':'+o.type]||0)+1);
console.log('not readable kinds', JSON.stringify(kinds));
