'use strict';
(() => {
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const time=value=>{const s=Math.max(0,Math.floor(value));return Math.floor(s/60)+':'+String(s%60).padStart(2,'0');};
  const number=value=>Number.isFinite(value)?value.toLocaleString('zh-CN'):'—';
  function transcriptRows(segments){
    return segments.map(s=>`<div class="transcript-row"><span>${time(s.start)}–${time(s.end)}</span><p>${esc(s.text)}</p></div>`).join('');
  }
  function comments(record){
    const e=record.evidence,roots=e.comments||[],maximum=roots.length?Math.max(...roots.map(c=>c.like_count||0)):null;
    return `<section class="video-comments" aria-labelledby="comments-${esc(record.bvid)}"><div class="evidence-heading"><div><div class="eyebrow teal">AUDIENCE COMMENTS</div><h3 id="comments-${esc(record.bvid)}">高赞评论与样本概览</h3></div><span class="evidence-tag">样本内按赞排序</span></div><p class="evidence-note">主评论 ${e.comment_root_count} 条 · 回复 ${e.comment_reply_count} 条${e.comments_status==='partial'?' · 采集受限':''}</p><div class="comment-list">${roots.map((c,i)=>`<article class="comment-item"><header><strong>样本 ${i+1}</strong><span>${number(c.like_count)} 赞 · 平台显示 ${number(c.reply_count)} 条回复</span></header><p>${esc(c.text)}</p><small>评论ID ${esc(c.id)}</small>${c.replies?.length?`<details><summary>查看已保存的 ${c.replies.length} 条回复</summary><div class="reply-list">${c.replies.map(r=>`<div><p>${esc(r.text)}</p><small>${number(r.like_count)} 赞 · 回复ID ${esc(r.id)}</small></div>`).join('')}</div></details>`:''}</article>`).join('')||'<p class="evidence-empty">未获取评论正文。</p>'}</div></section>`;
  }
  function render(record){
    const e=record.evidence;
    if(!e)return '';
    const parts=e.parts||[];
    const transcripts=parts.map(p=>`<section class="transcript-part"><h4>P${esc(p.page)} · ${esc(p.title||record.title)} <span class="transcript-state ${esc(p.status)}">${esc(p.status_label)}</span></h4>${p.segments.length?`<details class="full-transcript"><summary>展开带时间戳逐字稿（${p.segments.length} 段）</summary>${p.source?`<p class="evidence-note">来源：${esc(p.source)} · 时间精度：${esc(p.timestamp_precision||'未提供')}</p>`:''}<div class="full-transcript-scroll">${transcriptRows(p.segments)}</div></details>`:p.text?`<details class="full-transcript"><summary>展开纯文本逐字稿（无有效时间戳）</summary>${p.source?`<p class="evidence-note">来源：${esc(p.source)} · 时间精度：${esc(p.timestamp_precision||'未提供')}</p>`:''}<p class="plain-transcript">${esc(p.text)}</p></details>`:``}</section>`).join('');
    return `<div class="video-evidence"><section aria-label="逐字稿阅读"><div class="evidence-heading"><h3>逐字稿阅读</h3></div>${transcripts}</section>${comments(record)}</div>`;
  }

  window.VideoDetail={render};
})();
