const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {collect}=require('../bili_web.cjs');
test('deduplicate, stop on denial, resume from cache, refresh',async t=>{
  const out=fs.mkdtempSync(path.resolve('bili-fixture-'));
  t.after(()=>fs.rmSync(out,{recursive:true,force:true}));
  const opts={uid:'123',limit:3,out,refresh:'False',wait:async()=>{}};
  const row=i=>({mid:123,bvid:'BV'+String(i).padStart(10,'0'),created:1700000000+i,title:'sample '+i,length:'01:30'});
  const response=(data,code=0)=>({ok:()=>true,json:async()=>({data,code}),url:()=> 'https://api.bilibili.com/x/space/wbi/arc/search?mid=123&pn='+data?.page?.pn});
  let pn=0,calls=0;
  const page={goto:async()=>response({}),getByText:()=>({filter(){return this},first(){return this},click:async()=>{}}),
    waitForResponse:async match=>{
      pn=pn%2+1;
      const result=response({list:{vlist:(pn===1?[1,4]:[4,3,2]).map(row)},page:{pn,count:4}});
      assert(match(result));return result;
    }};
  const ctx={pages:()=>[page],request:{get:async url=>{
    if(++calls===2)return response(null,-352);
    const bvid=new URL(url).searchParams.get('bvid');
    return response({bvid,owner:{mid:123,name:'test'},pubdate:1700000000+Number(bvid.slice(2)),duration:90,title:'test',stat:{view:1,like:0,favorite:0,share:0,reply:0,coin:0,danmaku:0}});
  }}};
  const items=()=>Object.values(JSON.parse(fs.readFileSync(path.join(out,'manifest.json'))).items);
  await assert.rejects(collect(ctx,opts),/api_-352/);
  assert.equal(calls,2);assert.equal(items().filter(i=>i.pending).length,2);
  await collect(ctx,opts);
  assert.deepEqual(items().map(i=>i.id),[4,3,2].map(n=>row(n).bvid));
  assert.equal(calls,4);
  await collect(ctx,opts);assert.equal(calls,4);
  await collect(ctx,{...opts,refresh:'True'});assert.equal(calls,7);
});
