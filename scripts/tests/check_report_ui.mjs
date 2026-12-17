// Execute generated report code against a small DOM harness. This is not visual browser QA.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const root=path.resolve(process.argv[2]||'.');
const data=JSON.parse(fs.readFileSync(path.join(root,'视频数据.json'),'utf8'));
const html=fs.readFileSync(path.join(root,'index.html'),'utf8');
const payload=html.match(/<script id="report-data" type="application\/json">([\s\S]*?)<\/script>/)[1];
assert.deepEqual(JSON.parse(payload),data);
const nodes=new Map();
const node=id=>{
  if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',value:'',hidden:false,disabled:false,style:{},attributes:{},handlers:{},
    scrollLeft:0,clientWidth:1000,scrollWidth:Math.max(1000,data.records.length*140+60),offsetWidth:350,offsetHeight:220,
    classList:{toggle(){},remove(){}},setAttribute(k,v){this.attributes[k]=v;},removeAttribute(k){delete this.attributes[k];},focus(){},contains(){return false;},addEventListener(k,fn){const previous=this.handlers[k];this.handlers[k]=previous?e=>{previous(e);fn(e);}:fn;},
    insertAdjacentHTML(position,text){assert.equal(position,'beforeend');this.innerHTML+=text;},scrollIntoView(){},scrollTo({left}){this.scrollLeft=left;},scrollBy({left}){this.scrollLeft+=left;}});
  return nodes.get(id);
};
node('report-data').textContent=payload;
node('jump-menu').hidden=true;
const document={getElementById:node,querySelectorAll:()=>[],handlers:{},addEventListener(k,f){const previous=this.handlers[k];this.handlers[k]=previous?e=>{previous(e);f(e);}:f;}};
const context={document,window:{innerWidth:1440,innerHeight:1000,addEventListener(){}},Intl,Map,Set,Math,Number,String,Array,Date,JSON,console,matchMedia:()=>({matches:true}),IntersectionObserver:class{observe(){}}};
for(const file of ['video-detail.js','chart-navigation.js','report.js'])vm.runInNewContext(fs.readFileSync(path.join(root,'assets',file),'utf8'),context);
const count=(s,re)=>(s.match(re)||[]).length;
const keyEvent=key=>({key,preventDefault(){}});
function pickVideo(i){
  node('jump-toggle').handlers.click();
  assert.equal(node('jump-menu').hidden,false);
  node('jump-search').value=data.records[i].bvid;
  node('jump-search').handlers.input();
  assert.equal(count(node('jump-results').innerHTML,/role="option"/g),1);
  node('jump-search').handlers.keydown(keyEvent('Enter'));
  assert.equal(node('jump-menu').hidden,true);
  assert.equal(node('jump-toggle').attributes['aria-expanded'],'false');
}
assert.ok(html.indexOf('id="view-labels"')<html.indexOf('id="plot-scroll"')&&html.indexOf('id="plot-scroll"')<html.indexOf('id="rate-scroll"'),'One scrollbar lies between the two plots');
assert.equal(node('plot-scroll-width').style.width,(data.records.length*140+60)+'px');
if(data.records.length>8){
  const viewports=['plot-scroll','view-scroll','rate-scroll'];
  for(const [i,source] of viewports.entries()){
    node(source).scrollLeft=210*(i+1);node(source).handlers.scroll();
    for(const target of viewports)assert.equal(node(target).scrollLeft,210*(i+1));
  }
  node('plot-scroll').scrollLeft=0;node('plot-scroll').handlers.scroll();
}
if(data.records.length){
  node('jump-toggle').handlers.click();
  node('jump-search').value=data.records[0].title;node('jump-search').handlers.input();
  assert.ok(node('jump-results').innerHTML.includes('jump-option-0'),'Search accepts titles');
  node('jump-search').value='#01';node('jump-search').handlers.input();
  assert.ok(node('jump-results').innerHTML.includes('jump-option-0'),'Search accepts display numbers');
  node('jump-search').value='__no_such_video__';node('jump-search').handlers.input();
  assert.equal(count(node('jump-results').innerHTML,/role="option"/g),0);
  const before=node('detail').innerHTML;
  node('jump-search').handlers.keydown(keyEvent('Enter'));assert.equal(node('detail').innerHTML,before);
  node('jump-search').handlers.keydown(keyEvent('Escape'));assert.equal(node('jump-menu').hidden,true);
}
assert.equal(count(node('video-table').innerHTML,/<tr /g),Math.min(5,data.records.length));
assert.equal(node('catalog-toggle').hidden,data.records.length<=5);
assert.equal(node('catalog-toggle').attributes['aria-expanded'],'false');
assert.ok(/<details class="method-disclosure">/.test(html),'Source and notes start collapsed');
if(data.records.length>5){
  node('catalog-toggle').handlers.click();
  assert.equal(count(node('video-table').innerHTML,/<tr /g),data.records.length);
  assert.equal(node('catalog-toggle').attributes['aria-expanded'],'true');
  node('catalog-toggle').handlers.click();
  assert.equal(count(node('video-table').innerHTML,/<tr /g),5);
  const last=data.records.at(-1);
  node('search').value=last.bvid;
  node('search').handlers.input();
  assert.equal(count(node('video-table').innerHTML,/<tr /g),1,'Search covers records outside the first five');
  assert.equal(node('catalog-toggle').hidden,true);
  node('search').value='';node('search').handlers.input();
  const sortBy=key=>document.handlers.click({target:{closest(selector){return selector==='[data-sort]'?{dataset:{sort:key}}:null;}}});
  sortBy('view');
  const expected=[...data.records].sort((a,b)=>(b.view??-Infinity)-(a.view??-Infinity)||a.index-b.index)[0];
  assert.equal(node('video-table').innerHTML.match(/data-select="(\d+)"/)[1],String(expected.index-1),'Sort covers the entire batch before taking five');
  sortBy('index');
}
assert.equal(count(node('view-plot').innerHTML,/class="bar"/g),data.records.filter(r=>Number.isFinite(r.view)).length);
const rates=['duration_s','like_rate','favorite_rate','reply_rate','coin_rate','share_rate'];
assert.equal(count(node('rate-plot').innerHTML,/class="point"/g),data.records.reduce((sum,r)=>sum+rates.filter(k=>Number.isFinite(r[k])).length,0));
assert.ok(!/NaN|Infinity/.test(node('view-plot').innerHTML+node('rate-plot').innerHTML));
assert.ok(!/\stitle=|<title>/.test(node('view-labels').innerHTML+node('view-plot').innerHTML));
for(let i=0;i<data.records.length;i++){
  pickVideo(i);
  const r=data.records[i];
  assert.ok(node('detail').innerHTML.includes(r.bvid));
  assert.ok(node('detail').innerHTML.includes(r.transcript_status_label));
  assert.equal(count(node('detail').innerHTML,/class="transcript-part"/g),r.part_count);
  assert.equal(count(node('detail').innerHTML,/class="comment-item"/g),r.evidence.comments.length);
  assert.ok(!node('detail').innerHTML.includes('undefined'));
}
const before=node('rate-plot').innerHTML.match(/<circle[^>]*>/g);
node('comparison-mean').handlers.click();
assert.equal(node('comparison-mean').attributes['aria-pressed'],'true');
assert.equal(node('comparison-median').attributes['aria-pressed'],'false');
assert.deepEqual(node('rate-plot').innerHTML.match(/<circle[^>]*>/g),before);
const seconds=data.records.map(r=>r.duration_s).filter(Number.isFinite);
const durationPoints=()=>Array.from(node('rate-plot').innerHTML.matchAll(/data-series-key="duration_s" data-value="([^"]+)"/g), m=>Number(m[1]));
assert.equal(node('duration-scale').hidden,true);
assert.deepEqual(durationPoints(),seconds.map(v=>seconds.length===1?50:
  (seconds.filter(x=>x<v).length+(seconds.filter(x=>x===v).length-1)/2)/(seconds.length-1)*100));
node('rate-actual').handlers.click();
assert.deepEqual(durationPoints(),seconds);
assert.equal(node('duration-scale').hidden,!seconds.length);
if(seconds.length){
  const toggle=()=>document.handlers.click({target:{closest:selector=>selector==='[data-series]'?
    Object.assign(node('duration-toggle'),{dataset:{series:'duration_s'}}):null}});
  toggle();
  assert.equal(node('duration-scale').hidden,true);
  assert.deepEqual(durationPoints(),[]);
  toggle();
  assert.deepEqual(durationPoints(),seconds);
}
assert.equal(node('rank-baseline-key').hidden,true);
node('rate-percentile').handlers.click();
assert.equal(node('rank-baseline-key').hidden,false);
node('logarithmic').handlers.click();
assert.ok(!/NaN|Infinity/.test(node('view-plot').innerHTML));
node('linear').handlers.click();
assert.equal(data.default_timezone,'Asia/Shanghai');
node('search').value='__no_such_title_9f7d__';node('search').handlers.input();
assert.equal(node('video-table').innerHTML,'');
assert.equal(node('empty').hidden,false);
node('search').value='';node('search').handlers.input();
assert.equal(count(node('video-table').innerHTML,/<tr /g),Math.min(5,data.records.length));
console.log(JSON.stringify({ok:true,report:root,videos:data.records.length,checks:['中间滚动条与双向同步','定位搜索标题编号ID与键盘选择','默认5条与展开收起','全批搜索与排序','文件口径默认折叠','初始化与全部详情','缺失值不伪造','分P文稿状态','中位数与均值切换','排名及实际值切换','对数与北京时间','搜索与空状态','单一悬停提示'],visualCheck:false}));
