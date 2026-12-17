'use strict';
(() => {
  const DATA = JSON.parse(document.getElementById('report-data').textContent);
  const records = DATA.records;
  const $ = id => document.getElementById(id);
  const esc = x => String(x ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const num = x => Number.isFinite(x) ? x.toLocaleString('zh-CN') : '—';
  const pct = x => Number.isFinite(x) ? (x * 100).toFixed(2) + '%' : '—';
  const id = r => '#' + String(r.index).padStart(2, '0');
  const compact = x => x >= 10000 ? (x / 10000).toLocaleString('zh-CN', {maximumFractionDigits: x >= 100000 ? 0 : 1}) + '万' : num(x);
  const width = 140, height = 230, top = 36, baseline = 207, plotHeight = baseline - top;
  const plotWidth = records.length * width;
  const zone = 'Asia/Shanghai';
  let selected = 0, hovered = null, logarithmic = false;
  let rateMode = 'percentile', comparisonBasis = DATA.comparison_default || 'median';
  let sortKey = 'index', sortDirection = 1;
  let catalogExpanded = false;
  const catalogLimit = 5;
  let navigation;
  const active = new Set(['like_rate','favorite_rate','reply_rate','coin_rate','share_rate']);
  const series = [
    {key:'like_rate',label:'点赞率',color:'#296ad9',dash:''},
    {key:'favorite_rate',label:'收藏率',color:'#8352c7',dash:'7 3'},
    {key:'reply_rate',label:'评论率',color:'#b86721',dash:'2 4'},
    {key:'coin_rate',label:'投币率',color:'#087c6c',dash:'11 4'},
    {key:'share_rate',label:'分享率',color:'#bf3e73',dash:'8 3 2 3'}
  ];
  // Only the chart includes duration. Keep interaction tables and benchmarks unchanged.
  const durations = records.map(r=>r.duration_s).filter(Number.isFinite).sort((a,b)=>a-b);
  const durationRanks = new Map();
  for (let i=0; i<durations.length;) {
    let end=i+1;
    while (end<durations.length && durations[end]===durations[i]) end++;
    durationRanks.set(durations[i], durations.length===1 ? 50 : (i+(end-i-1)/2)/(durations.length-1)*100);
    i=end;
  }
  const curves = [...series, {key:'duration_s',label:'时长',color:'#e04432',dash:''}];
  if (durations.length) active.add('duration_s');
  $('duration-toggle').disabled = !durations.length;
  $('duration-toggle').classList.toggle('on', Boolean(durations.length));
  $('duration-toggle').setAttribute('aria-pressed',String(Boolean(durations.length)));
  const basisLabel = () => comparisonBasis==='median'?'中位数':'均值';
  const reference = key => DATA.benchmarks[key]?.[comparisonBasis] ?? null;
  const relative = (r,key) => Number.isFinite(r[key]) && Number.isFinite(reference(key)) && reference(key)>0 ? r[key]/reference(key)-1 : null;
  const rank = (r,key) => key==='duration_s' ? durationRanks.get(r.duration_s) : Number.isFinite(r[key]) && Number.isFinite(r[key+'_percentile']) ? r[key+'_percentile'] : null;
  const rankText = (r,key) => Number.isFinite(rank(r,key))?`百分位排名 ${rank(r,key).toFixed(1)} /100`:'百分位排名不可用';
  const ageText = r => Number.isFinite(r.publication_age_days)?(r.publication_age_days<1?'发布不足1天':`已发布${r.publication_age_days.toFixed(1)}天`):'发布天数未知';
  const deltaText = (r,key) => {
    const d=relative(r,key);
    if (!Number.isFinite(d)) return reference(key)===0?`${basisLabel()}为0，相对变化不可计算`:`${basisLabel()}比较不可用`;
    if (Math.abs(d)<1e-12) return `与${basisLabel()}持平`;
    return `${d>0?'高于':'低于'}${basisLabel()} ${Math.abs(d*100).toFixed(1)}%`;
  };
  const deltaClass = (r,key) => {
    const d=relative(r,key);
    return !Number.isFinite(d)?'na':d>0?'above':d<0?'below':'equal';
  };
  const deltaMarkup = (r,key) => `<span class="mean-delta ${deltaClass(r,key)}">${deltaText(r,key)}</span>`;
  function date(value, withTime = false) {
    if(!value||!Number.isFinite(new Date(value).getTime()))return '—';
    return new Intl.DateTimeFormat('sv-SE', {timeZone: zone, year:'numeric', month:'2-digit', day:'2-digit', ...(withTime ? {hour:'2-digit', minute:'2-digit'} : {})}).format(new Date(value));
  }
  function dateShort(value) { const d=date(value);return d==='—'?d:d.slice(5); }
  function duration(s) { if(!Number.isFinite(s))return '—'; const seconds=Math.round(s); return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0'); }
  function niceStep(max) {
    if (!Number.isFinite(max) || max <= 0) return 1;
    const raw = max / 5, base = Math.pow(10, Math.floor(Math.log10(raw)));
    return ([1,2,2.5,5,10].find(v => v * base >= raw) || 10) * base;
  }
  function renderHeader() {
    $('sample-count').textContent = `本次分析 ${records.length} 个作品 / ${DATA.summary.selected_parts} 个分P`;
    $('transcript-progress').textContent=`逐字稿可用 ${DATA.summary.ready_transcript_parts}/${DATA.summary.selected_parts} 个分P`;
    const captures = records.map(r => r.collected_at).filter(Boolean).sort();
    $('snapshot').textContent = '数据快照 ' + date(captures[captures.length-1], true);
    const published=records.map(r=>r.published_at).filter(v=>v&&Number.isFinite(new Date(v).getTime())).sort((a,b)=>new Date(a)-new Date(b));
    $('publication-range').textContent = '发布范围 ' + date(published[0]) + ' 至 ' + date(published.at(-1));
    navigation?.refresh();
    $('coverage-note').textContent = DATA.summary.scope + ` 评论为有限样本；${DATA.summary.comment_statuses.partial||0} 个作品的评论采集部分受限。`;
    $('report-warnings').textContent=DATA.warnings.length?'读取提示：'+DATA.warnings.join('；'):'';
  }
  function ticksMarkup(ticks, format, y, highlightRank = false) {
    return ticks.map(t => `<span ${highlightRank&&t===50?'class="rank-tick" aria-label="50分＝中位排名"':''} style="top:${y(t)}px">${format(t)}</span>`).join('');
  }
  function gridMarkup(ticks, y) {
    return ticks.map(t => `<line class="gridline" x1="0" y1="${y(t)}" x2="${plotWidth}" y2="${y(t)}"/>`).join('');
  }
  function bands() {
    return `<rect class="chosen-band" x="${selected*width}" y="0" width="${width}" height="${height}"/><rect class="hover-band" x="0" y="0" width="${width}" height="${height}" visibility="hidden"/>`;
  }
  function hits() {
    return records.map((r,i) => `<rect class="hit-zone" data-i="${i}" x="${i*width}" y="0" width="${width}" height="${height}" tabindex="0" role="button" aria-label="${esc(`${id(r)} ${r.title}，播放${num(r.view)}，${series.map(s=>s.label+pct(r[s.key])).join('，')}，时长 ${duration(r.duration_s)}，按回车查看详情`)}"/>`).join('');
  }
  function svg(content, label) {
    return `<svg width="${plotWidth}" height="${height}" viewBox="0 0 ${plotWidth} ${height}" role="group" aria-label="${label}">${content}</svg>`;
  }
  function renderCharts() {
    const maxViews = Math.max(1, ...records.map(r => r.view || 0));
    const viewStep = niceStep(maxViews);
    const viewMax = logarithmic ? Math.pow(10, Math.ceil(Math.log10(maxViews + 1))) : Math.ceil(maxViews/viewStep) * viewStep;
    const yView = x => baseline - (logarithmic ? Math.log10(x+1) / Math.log10(viewMax+1) : x / viewMax) * plotHeight;
    const viewTicks = logarithmic ? [0, ...Array.from({length:Math.ceil(Math.log10(viewMax))},(_,i)=>10**(i+1))] : Array.from({length:Math.round(viewMax/viewStep)+1},(_,i)=>i*viewStep);
    $('view-scale').innerHTML = ticksMarkup(viewTicks, compact, yView);
    $('view-plot').innerHTML = svg(bands() + gridMarkup(viewTicks, yView) + records.map((r,i) => {
      if (!Number.isFinite(r.view)) return `<text x="${i*width+width/2}" y="${baseline-6}" text-anchor="middle" fill="#526878" font-size="11">缺失</text>`;
      const y = yView(r.view), h = baseline-y;
      return `<rect class="bar" x="${i*width+47}" y="${y}" width="46" height="${h}" rx="4"/><text x="${i*width+width/2}" y="${y-21}" text-anchor="middle" font-size="12" fill="#385867">${compact(r.view)}</text><text class="bar-delta ${deltaClass(r,'view')}" x="${i*width+width/2}" y="${y-6}" text-anchor="middle" font-size="11">${deltaText(r,'view')}</text>`;
    }).join('') + hits(), logarithmic ? '播放量柱状图，对数刻度' : '播放量柱状图，线性刻度');
    const ranked=rateMode==='percentile';
    const rateValue = (r,key) => ranked ? rank(r,key) : r[key];
    const rateValues = records.flatMap(r => series.filter(s=>active.has(s.key)).map(s=>rateValue(r,s.key))).filter(Number.isFinite);
    const maxValue = Math.max(.01,...rateValues);
    const rateStep = ranked ? 25 : niceStep(maxValue);
    const rateMin = 0;
    const rateMax = ranked ? 100 : Math.ceil(maxValue/rateStep)*rateStep;
    const yRate = x => baseline - ((x-rateMin)/(rateMax-rateMin)) * plotHeight;
    const rateTicks = Array.from({length:Math.round((rateMax-rateMin)/rateStep)+1},(_,i)=>rateMin+i*rateStep);
    $('rate-scale').innerHTML = ticksMarkup(rateTicks, ranked?x=>String(x):x=>(x*100).toLocaleString('zh-CN',{maximumFractionDigits:2})+'%', yRate, ranked);
    const showDuration = active.has('duration_s');
    const separateAxis = showDuration && !ranked;
    const durationStep = Math.ceil(niceStep(durations.at(-1)));
    const durationMax = Math.max(1, Math.ceil((durations.at(-1) || 0)/durationStep))*durationStep;
    const yDuration = seconds => baseline - seconds/durationMax*plotHeight;
    const durationAxis = $('duration-scale');
    durationAxis.hidden = !separateAxis;
    durationAxis.innerHTML = separateAxis ? ticksMarkup(
      Array.from({length:durationMax/durationStep+1},(_,i)=>i*durationStep), duration, yDuration
    ) : '';
    const hasValues = showDuration || rateValues.length>0;
    let lines = '';
    for (const s of curves.filter(s=>active.has(s.key))) {
      const y = separateAxis && s.key==='duration_s' ? yDuration : yRate;
      let path = '', continuing = false;
      records.forEach((r,i) => {
        const value=rateValue(r,s.key);
        if (!Number.isFinite(value)) { continuing = false; return; }
        path += `${continuing?'L':'M'}${i*width+width/2},${y(value)} `;
        continuing = true;
      });
      lines += `<path d="${path}" fill="none" stroke="${s.color}" stroke-width="2.4" ${s.dash?`stroke-dasharray="${s.dash}"`:''}/>`;
      lines += records.map((r,i) => Number.isFinite(rateValue(r,s.key)) ? `<circle class="point" data-series-key="${s.key}" data-value="${rateValue(r,s.key)}" cx="${i*width+width/2}" cy="${y(rateValue(r,s.key))}" r="5" fill="${s.color}"/>` : '').join('');
    }
    const rankLine=ranked?`<g class="rank-baseline" aria-label="50分中位排名参考线"><line class="mean-line-halo" x1="0" y1="${yRate(50)}" x2="${plotWidth}" y2="${yRate(50)}"/><line class="mean-line" x1="0" y1="${yRate(50)}" x2="${plotWidth}" y2="${yRate(50)}"/></g>`:'';
    const seriesLabels=curves.filter(s=>active.has(s.key)).map(s=>s.label).join('、');
    $('rate-plot').innerHTML = svg(bands() + gridMarkup(rateTicks,yRate) + lines + rankLine + hits(), seriesLabels+(ranked?'百分位排名图':'实际值折线图'));
    $('rate-mode-label').textContent=ranked?'百分位排名，0–100':'左轴为互动率'+(separateAxis?' · 右轴为时长（分:秒）':'');
    $('rate-reading').textContent=!hasValues?'暂无有效数据':'';
    $('rate-reading').hidden=hasValues;
    $('rank-baseline-key').hidden=!ranked;
    for(const [key,isSelected] of [['rate-percentile',ranked],['rate-actual',!ranked]]){
      $(key).classList.toggle('selected',isSelected);
      $(key).setAttribute('aria-pressed',String(isSelected));
    }
    for (const target of ['view-labels','rate-labels']) {
      $(target).innerHTML = records.map((r,i)=>`<button class="axis-label ${i===selected?'chosen':''}" data-i="${i}" aria-label="${esc(id(r)+' · '+date(r.published_at)+' · '+r.title)}"><span class="axis-date">${dateShort(r.published_at)}</span><span class="axis-id">${id(r)}</span><span class="axis-title">${esc(r.title)}</span></button>`).join('');
    }
    for(const basis of ['median','mean']){
      $('comparison-'+basis).classList.toggle('selected',comparisonBasis===basis);
      $('comparison-'+basis).setAttribute('aria-pressed',String(comparisonBasis===basis));
    }
    $('linear').classList.toggle('selected',!logarithmic);
    $('logarithmic').classList.toggle('selected',logarithmic);
    $('linear').setAttribute('aria-pressed',String(!logarithmic));
    $('logarithmic').setAttribute('aria-pressed',String(logarithmic));
    updateRange();
  }
  function updateRange() {
    const viewport = $('plot-scroll');
    if(!records.length){$('visible-range').textContent='暂无可用B站作品';$('previous').disabled=true;$('next').disabled=true;return;}
    const start = Math.min(records.length-1,Math.max(0,Math.floor((viewport.scrollLeft-60)/width)));
    const end = Math.min(records.length-1,Math.floor((viewport.scrollLeft+viewport.clientWidth-60)/width));
    $('visible-range').textContent = `当前 ${id(records[start])}–${id(records[end])} / ${records.length}条`;
    $('previous').disabled = viewport.scrollLeft < 2;
    $('next').disabled = viewport.scrollLeft + viewport.clientWidth >= viewport.scrollWidth - 2;
  }
  function revealIndex(i) {
    const vp = $('plot-scroll'), left = i*width;
    if (left < vp.scrollLeft || left+width+60 > vp.scrollLeft+vp.clientWidth) vp.scrollTo({left:Math.max(0,left-100),behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
  }
  function select(i, scrollToDetail = false) {
    if (i<0 || i>=records.length) return;
    selected = i;
    navigation?.refresh();
    document.querySelectorAll('.chosen-band').forEach(e=>e.setAttribute('x',i*width));
    document.querySelectorAll('.axis-label').forEach(e=>e.classList.toggle('chosen',Number(e.dataset.i)===i));
    renderDetail();
    renderTable();
    revealIndex(i);
    if (scrollToDetail) $('detail').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});
  }
  function renderDetail() {
    if(!records.length){$('detail').innerHTML='<h2 id="detail-title">暂无可用B站作品</h2><p>先完成作品清单与元数据采集，再重新生成报告。</p>';return;}
    const r = records[selected];
    const metrics = [
      ['播放量',num(r.view),'累计播放次数','view'],['点赞率',pct(r.like_rate),num(r.like)+' 赞','like_rate'],['收藏率',pct(r.favorite_rate),num(r.favorite)+' 收藏','favorite_rate'],['评论率',pct(r.reply_rate),num(r.reply)+' 评论','reply_rate'],['投币率',pct(r.coin_rate),num(r.coin)+' 枚投币','coin_rate'],['分享率',pct(r.share_rate),num(r.share)+' 次分享','share_rate']
    ];
    $('detail').innerHTML = `<div class="detail-top"><div class="eyebrow teal">SELECTED VIDEO / 所选视频</div><div class="detail-nav"><button data-select="${selected-1}" ${selected===0?'disabled':''}>上一条</button><button data-select="${selected+1}" ${selected===records.length-1?'disabled':''}>下一条</button></div></div><div class="detail-heading"><span class="selected-index">${id(r)}</span><div><h2 id="detail-title">${esc(r.title)}</h2><div class="video-meta"><span>${esc(r.bvid)}</span><span class="transcript-state ${esc(r.transcript_status)}">逐字稿：${esc(r.transcript_status_label)}</span><span>发布 ${date(r.published_at,true)}</span><span>采集时${ageText(r)}</span><span>时长 ${duration(r.duration_s)}</span><span>统计 ${date(r.collected_at,true)}</span></div></div></div><div class="summary-block"><h3>${r.summary_status==='description_only'?'作者简介摘录':'内容概述'}</h3><p>${esc(r.summary)}</p><details class="summary-source"><summary>概述来源</summary><small>${esc(r.summary_basis)}</small></details></div><div class="detail-metrics">${metrics.map(([label,value,foot,key])=>`<div class="detail-metric"><span>${label}</span><strong>${value}</strong><small>${foot}</small>${deltaMarkup(r,key)}<small class="mean-base">${basisLabel()} ${key.endsWith('_rate')?pct(reference(key)):num(Number.isFinite(reference(key))?Math.round(reference(key)*10)/10:null)}</small><small class="rank-meta">${rankText(r,key)}</small></div>`).join('')}</div><div class="detail-links"><a class="primary" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">B站原视频</a>${Object.entries(r.files).map(([name,path])=>`<a href="${esc(path)}" target="_blank" rel="noopener">${esc(name)}</a>`).join('')}</div><details><summary>展开作者原始简介</summary><pre>${esc(r.description || '未提供')}</pre></details>`;
    if(window.VideoDetail){
      $('detail').insertAdjacentHTML('beforeend',window.VideoDetail.render(r));
    }
  }
  function renderTable() {
    const term = $('search').value.trim().toLowerCase();
    const filtered = records.filter(r=>!term || [id(r),r.bvid,r.title,r.summary].join(' ').toLowerCase().includes(term));
    filtered.sort((a,b) => {
      const av=a[sortKey], bv=b[sortKey];
      if (av==null) return bv==null?0:1;
      if (bv==null) return -1;
      return (av-bv)*sortDirection || a.index-b.index;
    });
    const visible = catalogExpanded ? filtered : filtered.slice(0,catalogLimit);
    $('table-count').textContent = `${visible.length} / ${filtered.length}`;
    $('catalog-status').textContent = term ? `找到 ${filtered.length} 条，显示 ${visible.length} 条` : `共 ${records.length} 条，当前显示 ${visible.length} 条`;
    $('catalog-toggle').hidden = filtered.length <= catalogLimit;
    $('catalog-toggle').textContent = catalogExpanded ? '收起，仅显示前5条' : `展开全部（还有 ${filtered.length-visible.length} 条）`;
    $('catalog-toggle').setAttribute('aria-expanded',String(catalogExpanded));
    $('empty').hidden = filtered.length>0;
    $('video-table').innerHTML = visible.map(r => `<tr class="${r.index===selected+1?'selected-row':''}"><td><span class="table-index">${id(r)}</span><span class="table-date">${date(r.published_at)}</span><span class="cell-raw">采集时${ageText(r)}</span><span class="cell-raw">${duration(r.duration_s)}</span><span class="transcript-state ${esc(r.transcript_status)}">${esc(r.transcript_status_label)}</span></td><td><button class="table-title" data-select="${r.index-1}" data-scroll="true">${esc(r.title)}</button>${r.summary!==r.title?`<p class="table-summary">${esc(r.summary)}</p>`:''}</td><td><span class="table-number">${num(r.view)}</span>${deltaMarkup(r,'view')}</td>${series.map(s=>{
      const countKey={like_rate:'like',favorite_rate:'favorite',reply_rate:'reply',coin_rate:'coin',share_rate:'share'}[s.key];
      const unit={like_rate:'赞',favorite_rate:'收藏',reply_rate:'评论',coin_rate:'枚投币',share_rate:'次分享'}[s.key];
      return `<td><span class="table-number">${pct(r[s.key])}</span>${deltaMarkup(r,s.key)}<span class="cell-raw">${num(r[countKey])} ${unit}</span></td>`;
    }).join('')}</tr>`).join('');
    document.querySelectorAll('[data-sort]').forEach(btn=>{
      const isActive=btn.dataset.sort===sortKey;
      btn.querySelector('span').textContent=isActive?(sortDirection===1?'↑':'↓'):'↕';
      btn.closest('th').setAttribute('aria-sort',isActive?(sortDirection===1?'ascending':'descending'):'none');
    });
  }
  function setHover(i, event) {
    hovered=i;
    document.querySelectorAll('.hover-band').forEach(el=>{el.setAttribute('x',i*width);el.setAttribute('visibility','visible');});
    document.querySelectorAll('.axis-label').forEach(el=>el.classList.toggle('hovered',Number(el.dataset.i)===i));
    const r=records[i], tooltip=$('tooltip');
    tooltip.innerHTML=`<strong>${id(r)} · ${esc(r.title)}</strong><small>时长 ${duration(r.duration_s)} · ${rankText(r,"duration_s")}</small><div class="tooltip-grid">${[['播放量','view'],...series.map(s=>[s.label,s.key])].map(([label,key])=>`<div><span>${label} ${key.endsWith('_rate')?pct(r[key]):num(r[key])}</span>${deltaMarkup(r,key)}<small class="rank-meta">${rankText(r,key)}</small></div>`).join('')}</div><small>${date(r.published_at)} · 采集时${ageText(r)}</small>`;
    tooltip.hidden=false;
    moveTooltip(event);
  }
  function moveTooltip(event) {
    const tip=$('tooltip');
    const rect=event.target.getBoundingClientRect();
    let x=Number.isFinite(event.clientX)&&event.clientX>0?event.clientX+16:rect.left+15;
    let y=Number.isFinite(event.clientY)&&event.clientY>0?event.clientY+18:rect.top+35;
    x=Math.max(8,Math.min(x,window.innerWidth-tip.offsetWidth-12));
    y=Math.max(8,Math.min(y,window.innerHeight-tip.offsetHeight-12));
    tip.style.left=x+'px';tip.style.top=y+'px';
  }
  function hideTooltip() {
    hovered=null;$('tooltip').hidden=true;
    document.querySelectorAll('.hover-band').forEach(el=>el.setAttribute('visibility','hidden'));
    document.querySelectorAll('.axis-label.hovered').forEach(el=>el.classList.remove('hovered'));
  }
  $('plot-track').addEventListener('pointerover',e=>{const t=e.target.closest('[data-i]');if(t)setHover(Number(t.dataset.i),e);});
  $('plot-track').addEventListener('pointermove',e=>{if(hovered!==null)moveTooltip(e);});
  $('plot-track').addEventListener('pointerout',e=>{const t=e.target.closest('[data-i]');if(t&&!t.contains(e.relatedTarget))hideTooltip();});
  $('plot-track').addEventListener('focusin',e=>{const t=e.target.closest('[data-i]');if(t)setHover(Number(t.dataset.i),e);});
  $('plot-track').addEventListener('focusout',hideTooltip);
  $('plot-track').addEventListener('keydown',e=>{if(e.key==='Escape')hideTooltip();if((e.key==='Enter'||e.key===' ')&&e.target.matches('.hit-zone')){e.preventDefault();hideTooltip();select(Number(e.target.dataset.i),true);}});
  document.addEventListener('click',e=>{
    const plot=e.target.closest('[data-i]');
    if(plot){hideTooltip();select(Number(plot.dataset.i),true);return;}
    const item=e.target.closest('[data-select]');
    if(item){select(Number(item.dataset.select),item.dataset.scroll==='true');return;}
    const btn=e.target.closest('[data-series]');
    if(btn){const key=btn.dataset.series;if(active.has(key)){if(active.size===1)return;active.delete(key);}else active.add(key);btn.classList.toggle('on',active.has(key));btn.setAttribute('aria-pressed',String(active.has(key)));hideTooltip();renderCharts();return;}
    const sort=e.target.closest('[data-sort]');
    if(sort){if(sortKey===sort.dataset.sort)sortDirection*=-1;else{sortKey=sort.dataset.sort;sortDirection=sortKey==='index'?1:-1;}renderTable();}
  });
  $('plot-scroll').addEventListener('scroll',()=>{updateRange();hideTooltip();},{passive:true});
  $('previous').addEventListener('click',()=>$('plot-scroll').scrollBy({left:-width*5,behavior:'smooth'}));
  $('next').addEventListener('click',()=>$('plot-scroll').scrollBy({left:width*5,behavior:'smooth'}));
  $('linear').addEventListener('click',()=>{logarithmic=false;hideTooltip();renderCharts();});
  $('logarithmic').addEventListener('click',()=>{logarithmic=true;hideTooltip();renderCharts();});
  $('rate-percentile').addEventListener('click',()=>{rateMode='percentile';hideTooltip();renderCharts();});
  $('rate-actual').addEventListener('click',()=>{rateMode='actual';hideTooltip();renderCharts();});
  for(const basis of ['median','mean']){
    $('comparison-'+basis).addEventListener('click',()=>{comparisonBasis=basis;hideTooltip();renderCharts();renderDetail();renderTable();});
  }
  $('search').addEventListener('input',()=>{catalogExpanded=false;renderTable();});
  $('catalog-toggle').addEventListener('click',()=>{
    catalogExpanded=!catalogExpanded;
    renderTable();
    if(!catalogExpanded)$('directory').scrollIntoView({behavior:'auto',block:'start'});
  });
  window.addEventListener('resize',updateRange);
  navigation=window.ChartNavigation.init({records,selectedIndex:()=>selected,select,identifier:r=>r.bvid});
  renderHeader();renderCharts();renderDetail();renderTable();
  window.ChartNavigation.initSidebar();
})();
