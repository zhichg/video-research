'use strict';
(() => {
  // Douyin report navigation. Mirrored scroll events must not cancel the originating animation.
  window.ChartNavigation = {
    initSidebar() {
      const links=Array.from(document.querySelectorAll('.sidebar nav a[href^="#"]'));
      const entries=links.map(link=>({link,id:link.getAttribute('href').slice(1)})).map(e=>({...e,section:document.getElementById(e.id)})).filter(e=>e.section);
      if(!entries.length)return;
      const offset=24;
      let pinned=null,queued=false;
      const maxScroll=()=>Math.max(0,document.documentElement.scrollHeight-window.innerHeight);
      function activate(id) {
        for(const entry of entries){
          const active=entry.id===id;
          entry.link.classList.toggle('active',active);
          if(active)entry.link.setAttribute('aria-current','location');
          else entry.link.removeAttribute('aria-current');
        }
      }
      function update() {
        if(pinned&&Math.abs(window.scrollY-pinned.y)<2){activate(pinned.id);return;}
        pinned=null;
        let current=entries[0];
        for(const entry of entries)if(entry.section.getBoundingClientRect().top<=offset+8)current=entry;
        const last=entries.at(-1);
        if(maxScroll()>0&&window.scrollY>=maxScroll()-2&&last.section.getBoundingClientRect().top<window.innerHeight-offset)current=last;
        activate(current.id);
      }
      function schedule() {
        if(queued)return;
        queued=true;
        window.requestAnimationFrame(()=>{queued=false;update();});
      }
      function jump(entry) {
        const top=Math.max(0,Math.min(maxScroll(),window.scrollY+entry.section.getBoundingClientRect().top-offset));
        pinned={id:entry.id,y:top};
        window.scrollTo({top,behavior:'instant'});
        activate(entry.id);
      }
      for(const entry of entries)entry.link.addEventListener('click',e=>{
        if(e.button>0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
        e.preventDefault();
        if(window.location.hash!=='#'+entry.id)window.history.pushState(null,'','#'+entry.id);
        jump(entry);
      });
      function restoreHash() {
        const entry=entries.find(e=>'#'+e.id===window.location.hash);
        if(entry)jump(entry);else{pinned=null;schedule();}
      }
      window.addEventListener('scroll',schedule,{passive:true});
      window.addEventListener('resize',()=>{pinned=null;schedule();});
      window.addEventListener('hashchange',restoreHash);
      window.addEventListener('popstate',restoreHash);
      window.addEventListener('load',restoreHash);
      if(typeof ResizeObserver!=='undefined'){
        const observer=new ResizeObserver(()=>{pinned=null;schedule();});
        for(const entry of entries)observer.observe(entry.section);
      }
      if(window.location.hash)restoreHash();else update();
    },
    init({records, selectedIndex, select, identifier}) {
      const $ = id => document.getElementById(id);
      const esc = x => String(x ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
      let matches = [], active = -1;
      const label = r => '#' + String(r.index).padStart(2,'0') + ' · ' + r.title;
      function paint() {
        $('jump-results').innerHTML = matches.map((i,n)=>`<div id="jump-option-${i}" role="option" aria-selected="${i===selectedIndex()}" class="jump-option${n===active?' active':''}" data-jump-index="${i}"><span>${esc(label(records[i]))}</span><small>${esc(identifier(records[i]))}</small></div>`).join('') || '<div class="jump-empty" role="status">没有匹配的视频</div>';
        if(active>=0)$('jump-search').setAttribute('aria-activedescendant','jump-option-'+matches[active]);
        else $('jump-search').removeAttribute('aria-activedescendant');
      }
      function filter() {
        const term=$('jump-search').value.trim().toLowerCase();
        matches=records.map((r,i)=>i).filter(i=>[label(records[i]),identifier(records[i])].join(' ').toLowerCase().includes(term));
        active=matches.length?0:-1;
        paint();
      }
      function close(returnFocus=false) {
        $('jump-menu').hidden=true;
        $('jump-toggle').setAttribute('aria-expanded','false');
        $('jump-search').setAttribute('aria-expanded','false');
        if(returnFocus)$('jump-toggle').focus();
      }
      function choose(i) {
        if(!Number.isInteger(i)||i<0||i>=records.length)return;
        select(i);
        close(true);
      }
      function open() {
        if(!records.length)return;
        $('jump-menu').hidden=false;
        $('jump-toggle').setAttribute('aria-expanded','true');
        $('jump-search').setAttribute('aria-expanded','true');
        $('jump-search').value='';
        filter();
        $('jump-search').focus();
      }
      $('jump-toggle').addEventListener('click',()=>{$('jump-menu').hidden?open():close();});
      $('jump-search').addEventListener('input',filter);
      $('jump-search').addEventListener('keydown',e=>{
        if(e.isComposing)return;
        if(e.key==='Escape'){e.preventDefault();close(true);return;}
        if(e.key==='Tab'){close();return;}
        if(e.key==='Enter'){e.preventDefault();if(active>=0)choose(matches[active]);return;}
        if(e.key==='ArrowDown'||e.key==='ArrowUp'){
          e.preventDefault();
          if(!matches.length)return;
          active=(active+(e.key==='ArrowDown'?1:-1)+matches.length)%matches.length;
          paint();
          document.getElementById('jump-option-'+matches[active])?.scrollIntoView({block:'nearest'});
        }
      });
      $('jump-results').addEventListener('mousedown',e=>{if(e.target.closest('[data-jump-index]'))e.preventDefault();});
      $('jump-results').addEventListener('click',e=>{const row=e.target.closest('[data-jump-index]');if(row)choose(Number(row.dataset.jumpIndex));});
      document.addEventListener('click',e=>{if(!e.target.closest('#video-picker'))close();});
      $('video-picker').addEventListener('focusout',e=>{if(!$('video-picker').contains(e.relatedTarget))close();});
      const viewports=['plot-scroll','view-scroll','rate-scroll'].map($);
      const mirroredScroll=new WeakMap();
      function sync(source) {
        const expected=mirroredScroll.get(source);
        mirroredScroll.delete(source);
        if(expected!==undefined&&Math.abs(source.scrollLeft-expected)<1)return;
        for(const target of viewports)if(target!==source&&Math.abs(target.scrollLeft-source.scrollLeft)>.5){mirroredScroll.set(target,source.scrollLeft);target.scrollLeft=source.scrollLeft;}
      }
      for(const viewport of viewports)viewport.addEventListener('scroll',()=>sync(viewport),{passive:true});
      function refresh() {
        const r=records[selectedIndex()];
        $('jump-label').textContent=r?label(r):'暂无视频';
        $('jump-id').textContent=r?identifier(r):'';
        $('jump-toggle').disabled=!r;
        $('plot-scroll-width').style.width=(records.length*140+60)+'px';
        sync($('plot-scroll'));
      }
      window.addEventListener('resize',()=>sync($('plot-scroll')));
      refresh();
      return {refresh};
    }
  };
})();
