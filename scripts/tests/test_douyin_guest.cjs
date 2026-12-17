'use strict';
// Browser integration with local HTML only. Every URL is intercepted and the context is offline.
const assert = require('node:assert/strict');
const { run } = require('../douyin_guest.cjs');
const a='7199999999999999999', b='7200000000000000000', c='7200000000000000001', z='7200000000000000002';
const profile='https://www.douyin.com/user/guest-test';
const job = {profile, douyin_id:'test-account', pending:[], known:[], withDuration:[],
             discover:true, module:process.argv[2]};
const seen=[], events=[];
async function setup(ctx) {
  await ctx.setOffline(true);
  await ctx.route('**/*', route=>{
    const url = new URL(route.request().url());
    if (url.origin !== 'https://www.douyin.com') return route.abort();
    let body='';
    if (url.href===profile) {
      body='<h1>测试作者</h1><p>抖音号：test-account</p><p>作品 4</p>' +
        '<a href="/video/7200000000000000099">外部推荐</a><section id="semiTabPanelvideo">' +
        [a,a,z,b,c].map(id=>'<a href="'+(id===z?'?modal_id=':'/video/')+id+'">作品</a>').join('')+'暂时没有更多了</section>';
    } else if(url.pathname.startsWith('/video/')) {
      const id=url.pathname.slice(7);
      seen.push(id);
      body=id===b ? '<main>请完成验证</main>' :
        '<h1>样本文案 #测试</h1><a href="'+profile+'">测试作者</a><div>1.2万 0 19 3 举报 发布时间：2026-01-01 11:00</div>' +
        '<span class="xgplayer-time">00:00 / 01:12</span><video width="640" height="360"></video>' +
        '<script>Object.defineProperty(document.querySelector("video"),"duration",{value:72.4});</script>';
      if(id===z) body=body.replace('1.2万 0 19 3',
        '<span data-e2e="video-player-digg">13</span><span data-e2e="feed-comment-icon">抢首评</span>'+
        '<span data-e2e="video-player-collect">10</span><span data-e2e="video-player-share">2</span>')+
        '<section data-e2e="comment-list">暂无评论</section>';
    }
    return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body});
  });
}
run(job, e=>events.push(e), setup).then(()=>{
  assert.equal(events[0].header.name,'测试作者');
  assert.deepEqual(events[1].list.ids,[a,z,b,c]);
  assert.deepEqual(events[2].row.display,['1.2万','0','19','3']);
  assert.equal(events[2].row.info.duration_ms,72400);
  assert.equal(events[2].row.author_url,profile);
  assert.equal(events[3].row.comment_empty,true);
  assert.deepEqual(events[3].row.display,['13','0','10','2']);
  assert.equal(events[4].issue,'blocked');
  assert.deepEqual(seen,[a,z,b]);
  console.log('Offline guest-page checks passed');
}).catch(e=>{console.error(e.message.slice(0,350));process.exitCode=1;});
