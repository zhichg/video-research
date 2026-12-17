'use strict';
// Real Chrome persistent profiles with synthetic local pages. No Douyin network or login.
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');
const {withSession,sessionPaths,checkUI}=require('../douyin_session.cjs');
const {run}=require('../douyin_guest.cjs');
const {chromium}=require(path.resolve(process.argv[2]));
const root=fs.mkdtempSync(path.join(process.cwd(),'.session-test-'));
const sessionDir=path.join(root,'isolated');
const profile='https://www.douyin.com/user/test';
const job={profile,known:[],pending:[],withDuration:[],sessionDir,loginTimeout:12};
let expired=false, cases=[], events=[];
const engine={launchPersistentContext(dir,opts){
  cases.push(opts.headless);
  return chromium.launchPersistentContext(dir,{...opts,headless:true});
}};
const options={channel:'chrome',chromiumSandbox:true,serviceWorkers:'block',acceptDownloads:false};
async function prepare(ctx){
  await ctx.setOffline(true);
  await ctx.route('**/*',route=>{
    if(route.request().url()!==profile) return route.abort();
    const signingIn=!cases.at(-1);
    const body=(signingIn?'<script>localStorage.setItem("test","yes")</script>':'')+
      (expired&&!signingIn?'<button>登录</button>':'<header><a href="/user/self"><img width="50" height="50"></a></header>');
    return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body});
  });
}
async function collect(page){
  await page.goto(profile);
  if(expired) {
    assert.equal(await checkUI(page),'login');
    expired=false;
    return 'login_required';
  }
  assert.equal(await page.evaluate(()=>localStorage.getItem('test')),'yes');
  assert.equal(await checkUI(page),'signed_in');
  return 'ok';
}
const invoke=()=>withSession({engine,options,job,prepare,collect,emit:e=>events.push(e)});
(async()=>{
  fs.writeFileSync(path.join(root,'unrelated.txt'),'untouched');
  assert.throws(()=>sessionPaths(root),/unsafe_session_dir/);
  assert.equal(fs.readFileSync(path.join(root,'unrelated.txt'),'utf8'),'untouched');
  await invoke();
  assert.deepEqual(cases,[false,true]);
  assert.equal(events.at(-1).session,'collected_after_restart');
  await invoke();
  assert.deepEqual(cases,[false,true,true]);
  assert.equal(events.at(-1).session,'collected_with_profile');
  expired=true;
  await invoke();
  assert.deepEqual(cases,[false,true,true,true,false,true]);
  assert.equal(events.at(-1).session,'collected_after_restart');
  assert.equal(events.filter(e=>e.session==='awaiting_scan').length,2);
  assert(!JSON.stringify(events).includes(sessionDir));
  const captured=[];
  await run({...job,sessionDir:undefined,discover:true,module:process.argv[2]},e=>captured.push(e),async ctx=>{
    await ctx.setOffline(true);
    await ctx.route('**/*',r=>r.fulfill({status:200,contentType:'text/html; charset=utf-8',
      body:'<h1>测试</h1>抖音号：test 作品 22 <footer><a href="/video/7199999999999999999">其他</a></footer><section data-e2e="user-post-list">服务异常，重新刷新拉取数据</section>'}));
  });
  assert.deepEqual(captured[1].list.ids,[]);
  assert.equal(captured[1].list.issue,'works_service_error');
  console.log('Offline persistence, reuse, expiry, dedicated folder and service-error tests passed.');
})().catch(err=>{console.error(err.message);process.exitCode=1}).finally(()=>{
  if(path.dirname(root)===process.cwd() && path.basename(root).startsWith('.session-test-'))
    fs.rmSync(root,{recursive:true,maxRetries:3,retryDelay:300});
});
