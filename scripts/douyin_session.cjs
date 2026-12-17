'use strict';
// Only an explicitly selected, dedicated directory. Never import/export browser state.
const fs = require('node:fs');
const path = require('node:path');
const {setTimeout: delay} = require('node:timers/promises');

function sessionPaths(base) {
  if (!path.isAbsolute(base)) throw Error('unsafe_session_dir');
  fs.mkdirSync(base, {recursive:true, mode:0o700});
  const marker = path.join(base, '.video-research-douyin');
  const profile = path.join(base, 'chrome');
  const ready = path.join(base, 'login-completed');
  if (fs.lstatSync(base).isSymbolicLink()) throw Error('unsafe_session_dir');
  if (!fs.existsSync(marker)) {
    if (fs.readdirSync(base).length) throw Error('unsafe_session_dir');
    fs.writeFileSync(marker, 'video-research-douyin-v1\n', {flag:'wx',mode:0o600});
  }
  for (const item of [marker,profile,ready]) {
    if (fs.lstatSync(item,{throwIfNoEntry:false})?.isSymbolicLink()) throw Error('unsafe_session_dir');
  }
  if (fs.readFileSync(marker,'utf8') !== 'video-research-douyin-v1\n') throw Error('unsafe_session_dir');
  return {profile,ready};
}

// Executed in the page. Only return UI state, never account data or QR contents.
function loginUI() {
  const visible = el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
  const body = document.body?.innerText || '';
  if (/验证码中间页|安全验证|请完成验证|验证后继续访问|访问过于频繁/.test(document.title+' '+body.slice(0,1000)))
    return 'blocked';
  if (location.origin !== 'https://www.douyin.com') return 'unknown';
  if (/登录后才能观看|请先登录后查看|登录后才可查看|登录后继续访问|扫码登录|登录后查看完整/.test(body))
    return 'login';
  const buttons = [...document.querySelectorAll('button,[role="button"],[data-e2e*="login"],a,span,div')];
  const login = buttons.find(el=>el.childElementCount<4 && el.textContent.length<12 &&
    /^(登录|登录抖音|登录\/注册)$/.test(el.textContent.trim()) && visible(el) &&
    el.getBoundingClientRect().top >= 0 && el.getBoundingClientRect().top < 110);
  if (login) return 'login';
  const avatar = [...document.querySelectorAll('a[href*="/user/self"] img,header [data-e2e*="avatar"] img,[data-e2e="top-user-info"] img')];
  if (avatar.some(visible) || /(^|\n)退出登录(\n|$)/.test(body)) return 'signed_in';
  return 'unknown';
}

async function checkUI(page) {
  return page.evaluate(loginUI).catch(()=>'unknown');
}

async function manualLogin(ctx, url, emit, seconds) {
  const page = ctx.pages()[0] || await ctx.newPage();
  const response = await page.goto(url,{waitUntil:'domcontentloaded',timeout:45000});
  if (!response?.ok()) return 'login_page_unavailable';
  emit({session:'awaiting_scan'});
  let opened=false, signed=0;
  const end=Date.now()+seconds*1000;
  while(Date.now()<end) {
    if (page.isClosed()) return 'window_closed';
    const state = await checkUI(page);
    if (state==='blocked') return 'blocked';
    if (state==='login' && !opened && new URL(page.url()).origin==='https://www.douyin.com') {
      const login = page.getByText(/^(登录|登录抖音)$/).filter({visible:true}).first();
      if (await login.isVisible().catch(()=>false)) {
        const rect=await login.boundingBox().catch(()=>null);
        if (rect && rect.y>=0 && rect.y<110) {
          opened=true;
          await login.click({timeout:2500}).catch(()=>{});
        }
      }
    }
    signed=state==='signed_in'?signed+1:0;
    if(signed>=3) return 'signed_in';
    await delay(1000);
  }
  return 'login_timeout';
}

async function withSession({engine,job,emit,options,prepare,collect}) {
  const {profile,ready}=sessionPaths(job.sessionDir);
  const timeout=job.loginTimeout || 300;
  const landing=job.known.length ? 'https://www.douyin.com/video/'+job.known[0] : job.profile;
  // A previous login may have succeeded even if that collection was interrupted.
  let interactive=job.reauth || !fs.existsSync(path.join(profile,'Local State'));
  let prompted=false;
  const fail=issue=>emit({sessionIssue:issue});
  for (;;) {
    let ctx,stage='launch';
    try {
      ctx=await engine.launchPersistentContext(profile,{...options,headless:!interactive});
      stage='prepare';
      await prepare(ctx);
      if (interactive) {
        prompted=true;
        stage='manual_login';
        const state=await manualLogin(ctx,landing,emit,timeout);
        if (!['signed_in','window_closed'].includes(state)) return fail(state);
        emit({session:'checking_restart'});
        interactive=false;
        continue;
      }
      stage='collect';
      const page=ctx.pages()[0] || await ctx.newPage();
      const result=await collect(page);
      if (result==='login_required') {
        if (prompted) return fail('login_not_confirmed');
        emit({session:'login_required'});
        interactive=true;
        continue;
      }
      if (result!=='blocked' && await checkUI(page)==='signed_in') {
        if(!fs.existsSync(ready)) fs.writeFileSync(ready,'collection-ok\n',{flag:'wx',mode:0o600});
        emit({session:prompted?'signed_in_after_restart':'signed_in_with_profile'});
      }
      if (result==='ok') emit({session:prompted?'collected_after_restart':'collected_with_profile'});
      return;
    } catch(e) {
      if (/ProcessSingleton|user data directory is already in use|profile.*in use/i.test(e.message))
        return fail('session_busy');
      if (e.name==='TimeoutError') return fail('navigation_timeout');
      const kind=e.message.match(/net::ERR_[A-Z_]+|EACCES|EPERM|ENOENT|EEXIST|Target closed|has been closed/)?.[0];
      console.error(stage,e.name,kind||'',e.stack?.match(/douyin_(?:guest|session)\.cjs:\d+:\d+/)?.[0]||'');
      return fail(stage+'_failed');
    } finally {
      if(ctx) await ctx.close().catch(()=>{});
    }
  }
}
module.exports={sessionPaths,checkUI,withSession};
