// Exercise the sidebar against long sections, a short page tail, and layout changes.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';

const ids=['comparison','detail','directory','method'];
const layout={tops:[200,1800,8000,10000],height:10200};
const handlers={},observers=[];
const window={scrollY:0,innerHeight:900,location:{hash:''},
  history:{pushState(a,b,hash){window.location.hash=hash;}},
  addEventListener(type,fn){(handlers[type]??=[]).push(fn);},
  requestAnimationFrame(fn){fn();},
  scrollTo({top}){this.scrollY=top;}
};
const sections=ids.map((id,i)=>({id,getBoundingClientRect(){return {top:layout.tops[i]-window.scrollY};}}));
const links=ids.map(id=>({active:false,attributes:{href:'#'+id},handlers:{},
  getAttribute(k){return this.attributes[k];},setAttribute(k,v){this.attributes[k]=v;},removeAttribute(k){delete this.attributes[k];},
  addEventListener(type,fn){this.handlers[type]=fn;}
}));
for(const link of links)link.classList={toggle(name,value){if(name==='active')link.active=value;}};
const document={querySelectorAll(){return links;},getElementById(id){return sections.find(s=>s.id===id);},documentElement:{get scrollHeight(){return layout.height;}}};
const context={window,document,ResizeObserver:class{constructor(fn){observers.push(fn);}observe(){}},console};
const source=fileURLToPath(new URL('../../assets/bilibili-report/chart-navigation.js',import.meta.url));
vm.runInNewContext(fs.readFileSync(source,'utf8'),context);
window.ChartNavigation.initSidebar();
function active(id){
  assert.deepEqual(links.filter(l=>l.active).map(l=>l.attributes.href),['#'+id]);
  for(const link of links)assert.equal(link.attributes['aria-current'],link.active?'location':undefined);
}
function fire(type){for(const fn of handlers[type]||[])fn();}
function scroll(y){window.scrollY=y;fire('scroll');}
function click(id){let prevented=false;links[ids.indexOf(id)].handlers.click({button:0,preventDefault(){prevented=true;}});assert.ok(prevented);}
active('comparison');
click('detail');assert.equal(window.scrollY,1776);active('detail');
scroll(5000);active('detail'); // A long section stays active despite its small visible proportion.
scroll(7976);active('directory');
scroll(9300);active('method'); // A short last section cannot reach the top of the viewport.
scroll(2500);active('detail');
scroll(0);active('comparison');

layout.tops=[200,1800,8000,8300];layout.height=8500;
click('directory');assert.equal(window.scrollY,7600);fire('scroll');active('directory');
click('method');assert.equal(window.scrollY,7600);fire('scroll');active('method');
scroll(7500);active('detail');

layout.tops=[200,1800,4500,6300];layout.height=6500;window.scrollY=5600;
for(const fn of observers)fn();active('method'); // Recompute when transcripts or the catalog change height.
window.location.hash='#directory';fire('popstate');assert.equal(window.scrollY,4476);active('directory');
window.location.hash='#comparison';fire('hashchange');assert.equal(window.scrollY,176);active('comparison');
const before=window.scrollY;
links[1].handlers.click({button:0,ctrlKey:true,preventDefault(){throw Error('Modified clicks must retain native behavior');}});
assert.equal(window.scrollY,before);
console.log(JSON.stringify({ok:true,checks:['准确对齐点击目标','长详情区滚动高亮','页尾短区块','底部多个区块可见时保留所点击项','动态内容高度变化','锚点与后退','aria-current'],visualCheck:false}));
