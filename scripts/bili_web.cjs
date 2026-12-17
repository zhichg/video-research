'use strict';
const fs=require('node:fs'), path=require('node:path');
const [core,session,uid,limitStr,out,loginOnly,refresh]=process.argv.slice(2);
const limit=Number(limitStr), wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const origin='https://www.bilibili.com/', api='https://api.bilibili.com';
async function launch(headless) {
  const ctx=await require(core).chromium.launchPersistentContext(session,{
    headless,channel:'chrome',chromiumSandbox:true,serviceWorkers:'block',acceptDownloads:false,
    args:['--disable-sync','--no-first-run']});
  await ctx.route('**/*',route=>{
    const r=route.request(),u=new URL(r.url());
    return r.resourceType()==='media'||/\.(flv|m4s|mp4|mp3|m3u8)$|subtitle|\/player\/|\/playurl/i.test(u.pathname)
      ?route.abort():route.continue();
  });
  return ctx;
}
async function login(){
  const ctx=await launch(false);
  try{
    const page=ctx.pages()[0]||await ctx.newPage();
    const resp=await page.goto('https://passport.bilibili.com/login?gourl=https%3A%2F%2Fwww.bilibili.com%2F',{waitUntil:'domcontentloaded'});
    console.log('login page',resp.status());
    if(!resp.ok())throw Error('login_http_'+resp.status());
    let crossed=false;
    page.on('request',req=>{
      if(req.isNavigationRequest()&&new URL(req.url()).hostname==='passport.bilibili.cn')crossed=true;
    });
    for(let i=0;i<360&&!page.isClosed();i++){
      if(new URL(page.url()).hostname==='www.bilibili.com'){await wait(1500);break}
      if(crossed){crossed=false;await wait(1500);if(await nav(ctx))break}
      if(i===3)console.log('waiting for login');
      await wait(1000);
    }
  }finally{await ctx.close().catch(()=>{})}
}
async function nav(ctx){
  const res=await ctx.request.get(api+'/x/web-interface/nav',{headers:{Referer:origin}});
  if(!res.ok())throw Error('nav_http_'+res.status());
  const j=await res.json();
  if(![0,-101].includes(j.code))throw Error('nav_code_'+j.code);
  return !!j.data?.isLogin;
}
async function main(){
  if(!/^\d+$/.test(uid)||!Number.isInteger(limit)||limit<1||limit>500)throw Error('invalid_input');
  if(loginOnly==='True')await login();
  let ctx=await launch(true);
  try{
    if(!await nav(ctx)){
      if(loginOnly==='True')throw Error('login_required');
      await ctx.close();await login();ctx=await launch(true);
      if(!await nav(ctx))throw Error('login_required');
    }
    console.log('login verified');
    if(loginOnly!=='True')await collect(ctx,{uid,limit,out,refresh,wait});
  }finally{await ctx.close().catch(()=>{})}
}
if(require.main===module)main().catch(e=>{console.error(/^[a-z_0-9-]+$/.test(e.message)?e.message:e.name+' '+(e.message.match(/net::\w+/)?.[0]||'browser_error'));process.exitCode=1});
const now=()=>new Date().toISOString();
const read=file=>fs.existsSync(file)?JSON.parse(fs.readFileSync(file,'utf8')):null;
function save(file,obj){
  fs.mkdirSync(path.dirname(file),{recursive:true});
  fs.writeFileSync(file+'.tmp',JSON.stringify(obj,null,2));
  fs.renameSync(file+'.tmp',file);
}
async function data(res){
  if(!res.ok())throw Error('http_'+res.status());
  const j=await res.json();
  if(j.code!==0)throw Error('api_'+j.code);
  return j.data;
}
const fields=['view','like','favorite','reply','share','coin','danmaku'];
const valid=n=>Number.isSafeInteger(n)&&n>=0;
function cleanStats(s){return Object.fromEntries(fields.map(k=>[k,valid(s[k])?s[k]:null]))}
module.exports={collect};
async function collect(ctx,{uid,limit,out,refresh,wait}){
  const url='https://space.bilibili.com/'+uid+'/upload/video';
  const page=ctx.pages()[0]||await ctx.newPage();
  const list=new Map(), source={input:url,at:now(),limit,status:'partial',pages:0};
  const manifest={schema_version:'1.0',created_at:now(),sources:[source],items:{}};
  const file=path.join(out,'manifest.json');
  const checkpoint=()=>save(file,manifest);
  try{
    for(let pn=1;pn<=Math.ceil(limit/10)+2;pn++){
      const response=page.waitForResponse(r=>{
        const u=new URL(r.url());
        return u.origin===api&&/^\/x\/space\/(wbi\/)?arc\/search$/.test(u.pathname)
          &&u.searchParams.get('mid')===uid&&Number(u.searchParams.get('pn')||1)===pn;
      },{timeout:25000}).catch(()=>null);
      if(pn===1){
        const doc=await page.goto(url,{waitUntil:'domcontentloaded'});
        if(!doc.ok())throw Error('profile_http_'+doc.status());
      }else{
        await wait(1500);
        await page.getByText(/^下一页$/).filter({visible:true}).first().click({timeout:6000});
      }
      const res=await response;
      if(!res)throw Error('list_unavailable');
      const order=new URL(res.url()).searchParams.get('order');
      if(order&&order!=='pubdate')throw Error('unexpected_order');
      const d=await data(res), rows=d.list?.vlist;
      if(!Array.isArray(rows)||Number(d.page?.pn)!==pn)throw Error('invalid_page');
      const before=list.size;
      for(const row of rows){
        if(!/^BV[a-zA-Z0-9]{10}$/.test(row.bvid)||String(row.mid)!==uid||!valid(row.created)||!row.created)throw Error('invalid_video');
        list.set(row.bvid,row);
      }
      source.pages=pn;source.total=d.page.count;source.unique=list.size;
      console.log('page',pn,list.size,'of',source.total);
      save(path.join(out,'discovery.json'),{...source,ids:[...list.keys()]});
      if(list.size>=limit||list.size===source.total)break;
      if(list.size===before)throw Error('no_progress');
    }
    const selected=[...list.values()].sort((a,b)=>b.created-a.created).slice(0,limit);
    if(!selected.length)throw Error('empty_list');
    const tasks=[];
    for(const row of selected){
      const id=row.bvid,key='bilibili_'+id+'_p1',target=path.join(out,'videos',key,'metadata.json');
      const link=origin+'video/'+id;
      const item=manifest.items[key]={key,id,url:link,platform:'bilibili',status:'metadata_only'};
      const old=read(target);
      if(old&&(old.id!==id||String(old.author.mid)!==uid))throw Error('cache_mismatch');
      if(!old)save(target,{id,platform:'bilibili',aid:row.aid,url:link,title:row.title,author:{name:row.author,mid:uid},
        published_at:new Date(row.created*1000).toISOString(),collected_at:now(),description:row.description,
        duration_s:/^\d+(:\d+)+$/.test(row.length)?row.length.split(':').reduce((s,v)=>s*60+Number(v),0):null,
        statistics:cleanStats({view:row.play,reply:row.comment,danmaku:row.video_review}),source:'profile'});
      if(refresh==='True'||old?.source!=='detail'||fields.some(k=>!valid(old.statistics[k]))){
        item.pending=true;tasks.push({id,target,item});
      }
    }
    checkpoint();
    for(const {id,target,item} of tasks){
      await wait(1250);
      const d=await data(await ctx.request.get(api+'/x/web-interface/view?bvid='+id,{headers:{Referer:item.url}}));
      if(d.bvid!==id||String(d.owner?.mid)!==uid||!valid(d.pubdate)||!d.pubdate||!d.stat)throw Error('detail_mismatch');
      save(target,{id,platform:'bilibili',aid:d.aid,cid:d.cid,url:item.url,title:d.title,author:{name:d.owner.name,mid:uid},
        published_at:new Date(d.pubdate*1000).toISOString(),collected_at:now(),description:d.desc,duration_s:d.duration,
        statistics:cleanStats(d.stat),statistics_scope:'whole_video_all_parts',source:'detail'});
      delete item.pending;checkpoint();console.log('detail',id);
    }
    source.status=selected.length===limit?'limited':'partial';
    source.finished_at=now();checkpoint();
    const errorFile=path.join(out,'last-error.json');
    if(fs.existsSync(errorFile))fs.unlinkSync(errorFile);
  }catch(e){
    source.error=/^[a-z0-9_-]+$/.test(e.message)?e.message:e.name;
    save(path.join(out,'last-error.json'),source);
    if(Object.keys(manifest.items).length&&fs.existsSync(file)&&read(file).created_at===manifest.created_at)checkpoint();
    throw e;
  }
}
