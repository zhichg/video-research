'use strict';
// Only public author and video pages. Login is opt-in and uses a dedicated profile.
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const { setTimeout: delay } = require('node:timers/promises');
const {withSession,checkUI}=require('./douyin_session.cjs');
const origin = 'https://www.douyin.com';
const validID = id => typeof id === 'string' && /^\d{16,24}$/.test(id);

function browserEngine(modulePath) {
  const local = createRequire(path.resolve('package.json'));
  return (modulePath ? require(path.resolve(modulePath)) : local('playwright-core')).chromium;
}

function isBlocked(session) {
  const body = document.body?.innerText || '';
  return /验证码中间页|安全验证|请完成验证|验证后继续访问|访问过于频繁/.test(
    document.title + ' ' + body.slice(0, 900)) ||
    (!session && /登录后才能观看|登录后才可查看|登录后查看|登录后继续访问/.test(body));
}

async function open(page, url, session=false) {
  const response = await page.goto(url, {waitUntil:'domcontentloaded', timeout:45000});
  if ([401,403,412,429].includes(response?.status())) return 'blocked';
  if (!response?.ok()) return 'unavailable';
  if (new URL(page.url()).origin !== origin || await page.evaluate(isBlocked,session).catch(()=>false)) return 'blocked';
  return null;
}

async function home(page, job) {
  const issue = await open(page, job.profile, !!job.sessionDir);
  if (issue) return {issue};
  await page.waitForFunction(() => (document.querySelector('h1') &&
    document.body.innerText.includes('抖音号')) || /安全验证|请完成验证|登录后继续访问/.test(document.body.innerText),
    null, {timeout:30000}).catch(()=>{});
  if (job.sessionDir && await checkUI(page)==='login') return {issue:'login_required'};
  if (await page.evaluate(isBlocked,!!job.sessionDir)) return {issue:'blocked'};
  const header = await page.evaluate(() => {
    const body = document.body?.innerText || '';
    const total = body.match(/作品\s*(\d+)(?=\s|$)/)?.[1];
    return {url: location.origin + location.pathname.replace(/\/$/, ''),
      name: document.querySelector('h1')?.innerText.trim(),
      douyin_id: body.match(/抖音号[：:]\s*([^\s]+)/)?.[1], total: total ? Number(total) : null};
  });
  if (header.url !== job.profile || !header.name || !header.douyin_id ||
      (job.douyin_id && header.douyin_id !== job.douyin_id)) return {issue:'profile_mismatch'};
  return header;
}

async function discover(page, total) {
  const ids = new Set(), notes = new Set();
  let idle = 0, end = false, issue = null;
  // Wait for the actual works tab, not unrelated links in the footer.
  await page.waitForFunction(()=>[...document.querySelectorAll(
    '[data-e2e="user-post-list"],#semiTabPanelvideo,#semiTabPanelpost')].some(el=>
      el.getClientRects().length && (el.querySelector('a[href*="/video/"],a[href*="/note/"],a[href*="modal_id="]') ||
      /服务异常|暂无作品/.test(el.innerText))) ||
    /安全验证|请完成验证/.test(document.body.innerText),null,{timeout:30000}).catch(()=>{});
  // Only the works tab. Never enumerate navigation links or recommendations on the full page.
  for (let step=0; step<150 && idle<5; step++) {
    if (await page.evaluate(isBlocked)) { issue='blocked'; break; }
    const part = await page.evaluate(() => {
      const cards='a[href*="/video/"],a[href*="/note/"],a[href*="modal_id="]';
      const panel = [...document.querySelectorAll('[data-e2e="user-post-list"],#semiTabPanelvideo,#semiTabPanelpost')]
        .find(el=>el.getClientRects().length && el.querySelector(cards));
      if (!panel) {
        const box=document.querySelector('[data-e2e="user-post-list"],#semiTabPanelvideo,#semiTabPanelpost');
        return {issue:!box?'works_panel_missing':/服务异常|服务器开小差/.test(box.innerText)?'works_service_error':'no_video_links'};
      }
      const links = [...panel.querySelectorAll(cards)].filter(a=>a.getClientRects().length);
      return {ids:links.filter(a=>a.origin===location.origin).map(a=>a.pathname.match(/^\/video\/(\d+)\/?$/)?.[1] ||
              (a.pathname===location.pathname ? new URL(a.href).searchParams.get('modal_id') : null)),
              notes:links.filter(a=>a.origin===location.origin).map(a=>a.pathname.match(/^\/note\/(\d+)\/?$/)?.[1]),
              end:/暂时没有更多了|已加载全部作品/.test(panel.innerText)};
    });
    if (part.issue) { issue=part.issue; break; }
    const before = ids.size+notes.size;
    part.ids.filter(validID).forEach(id=>ids.add(id));
    part.notes.filter(validID).forEach(id=>notes.add(id));
    end = part.end;
    if (end || (total && ids.size+notes.size>=total)) break;
    idle = before===ids.size+notes.size ? idle+1 : 0;
    await page.mouse.move(720,640);
    await page.mouse.wheel(0,1450);
    await delay(1000);
  }
  return {ids:[...ids], notes:[...notes], end, issue};
}

// Executed inside the page. Extract just the heading, author link, time and interaction labels.
function readDetail({id, profile, name}) {
  const body = document.body?.innerText || '';
  const author = [...document.querySelectorAll('a[href*="/user/"]')].find(a=>
    a.origin+a.pathname.replace(/\/$/, '')===profile && a.innerText.trim().replace(/^@/,'')===name &&
    a.getClientRects().length);
  const published = body.match(/发布时间[：:]\s*(20\d\d-\d\d-\d\d \d\d:\d\d)/)?.[1];
  const values = body.match(/(\d+(?:\.\d+)?[万亿]?)\s+(\d+(?:\.\d+)?[万亿]?)\s+(\d+(?:\.\d+)?[万亿]?)\s+(\d+(?:\.\d+)?[万亿]?)\s+举报\s+发布时间/);
  const labels = ['video-player-digg','feed-comment-icon','video-player-collect','video-player-share']
    .map(key=>document.querySelector('[data-e2e="'+key+'"]')?.innerText?.trim().split('\n')[0]);
  // A generic "评论" action alone is not evidence of zero.
  const noComments = !values && labels[1]==='抢首评' &&
    [...document.querySelectorAll('[data-e2e="comment-list"]')].some(el=>
      el.getClientRects().length && /(^|\s)暂无评论(\s|$)/.test(el.innerText));
  if(noComments) labels[1]='0';
  const players = [...document.querySelectorAll('video')].filter(v=>{
    const r=v.getBoundingClientRect();
    return r.width>200 && r.height>100 && Number.isFinite(v.duration) && v.duration>0;
  });
  const duration = players.length===1 ? Math.round(players[0].duration*1000) : null;
  const shown = document.querySelector('.xgplayer-time')?.innerText.trim().split('/').pop()?.trim();
  if (!author || location.origin!=='https://www.douyin.com' || location.pathname!=='/video/'+id) return null;
  return {id, url:location.origin+location.pathname, author_url:profile, author_name:name,
    ...(noComments ? {comment_empty:true} : {}),
    description:document.querySelector('h1')?.innerText?.trim(), published_display:published,
    display:(values?.slice(1) || labels).map(v=>/^(?:\d+|\d+(?:\.\d+)?[万亿])$/.test(v) ? v : null),
    info:{duration_ms:duration, shown:/^\d+:\d\d(?::\d\d)?$/.test(shown) ? shown : null},
    collected_at:new Date().toISOString()};
}

async function detail(page, target) {
  const issue = await open(page, origin+'/video/'+target.id, target.session);
  if (issue) return {issue};
  const stop = Date.now()+23000;
  let result;
  do {
    await delay(500);
    if (await page.evaluate(isBlocked,target.session).catch(()=>false)) return {issue:'blocked'};
    if(target.session && await checkUI(page)==='login') return {issue:'login_required'};
    result = await page.evaluate(readDetail,target).catch(()=>null);
    if (result?.published_display && result.description && result.display.every(Boolean) &&
        (result.info.duration_ms || target.knownDuration)) break;
  } while (Date.now()<stop);
  return result?.published_display ? {row:result} : {issue:'detail_unverified'};
}

async function run(job, emit, prepareContext) {
  if (!/^https:\/\/www\.douyin\.com\/user\/[\w-]+$/.test(job.profile) ||
      ![...job.pending,...job.known].every(validID)) throw Error('invalid_input');
  const engine = browserEngine(job.module);
  const options={channel:'chrome',chromiumSandbox:true,
    args:['--mute-audio','--autoplay-policy=user-gesture-required'],
    locale:'zh-CN',timezoneId:'Asia/Shanghai',viewport:{width:1440,height:940},
    serviceWorkers:'block',acceptDownloads:false};
  async function prepare(context) {
    if (prepareContext) await prepareContext(context);
    await context.addInitScript(()=>{
      for(const name of ['play','loadedmetadata']) document.addEventListener(name,e=>{
        if(e.target.tagName==='VIDEO') e.target.pause();
      },true);
    });
  }
  const done=new Set();
  async function collect(page) {
    const header=await home(page,job);
    if (job.sessionDir && header.issue==='login_required') return 'login_required';
    emit({header});
    if(header.issue) return 'partial';
    const pending = new Set(job.pending);
    let complete=true;
    if(job.discover) {
      const list = await discover(page,header.total);
      if(job.sessionDir && list.issue!=='blocked' && !list.ids.length &&
          await checkUI(page)==='login') return 'login_required';
      emit({list});
      if(list.issue==='blocked') return 'blocked';
      if(list.issue || !list.ids.length) complete=false;
      const known = new Set(job.known);
      for (const id of list.ids) if(!known.has(id)) pending.add(id);
    }
    let errors=0;
    for (const id of pending) {
      if (done.has(id)) continue;
      const value = await detail(page,{id,name:header.name,profile:job.profile,
        knownDuration:job.withDuration.includes(id),session:!!job.sessionDir}).catch(()=>({issue:'navigation_error'}));
      if(job.sessionDir && value.issue==='login_required') return 'login_required';
      emit({id,...value});
      if(value.row) done.add(id);
      else complete=false;
      errors = value.row ? 0 : errors+1;
      if (value.issue==='blocked' || errors>=3) return 'partial';
      await delay(900);
    }
    return complete?'ok':'partial';
  }
  if(job.sessionDir) return withSession({engine,job,emit,options,prepare,collect});
  const {channel,chromiumSandbox,args,...contextOptions}=options;
  const browser=await engine.launch({channel,headless:true,chromiumSandbox,args});
  try {
    const context=await browser.newContext(contextOptions);
    await prepare(context);
    await collect(await context.newPage());
  } finally { await browser.close(); }
}

if (require.main===module) {
  const job = JSON.parse(fs.readFileSync(0,'utf8'));
  const emit = data=>process.stdout.write(JSON.stringify(data)+'\n');
  run(job,emit).catch(e=>{
    const issue = e.code==='MODULE_NOT_FOUND'?'playwright_core_missing':
      ['unsafe_session_dir','invalid_input'].includes(e.message)?e.message:
      ['EACCES','EPERM','EEXIST','ENOENT','ENOTDIR'].includes(e.code)?'directory_'+e.code:'browser_session_failed';
    const frame=e.stack?.match(/douyin_(?:guest|session)\.cjs:\d+:\d+/)?.[0];
    if(frame) console.error(e.name,frame);
    emit({sessionIssue:issue});
  });
}
module.exports = {run};
