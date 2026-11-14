'use strict';
const slides=[...document.querySelectorAll('.slide')];
const deck=document.querySelector('#deck');
const metadata=JSON.parse(document.querySelector('#deck-content').textContent);
const toc=document.querySelector('#toc'),detail=document.querySelector('#detail-dialog'),viewer=document.querySelector('#viewer');
const prev=document.querySelector('#prev'),next=document.querySelector('#next'),detailsButton=document.querySelector('#details');
let current=0;
function fit(){const controls=document.querySelector('#controls').getBoundingClientRect().height;const scale=Math.min(innerWidth/1600,(innerHeight-controls)/900);deck.style.setProperty('--scale',Math.max(.1,scale));}
function indexForHash(){const id=decodeURIComponent(location.hash.slice(1)).replace(/^participation$/,'scale');const i=slides.findIndex(s=>s.id===id);if(i>=0)return i;const num=Number(id);return Number.isInteger(num)&&num>=1&&num<=slides.length?num-1:0;}
function show(index,push=true){index=Math.max(0,Math.min(slides.length-1,index));const direction=index<current?'back':'forward';current=index;slides.forEach((s,i)=>{s.classList.toggle('active',i===index);s.setAttribute('aria-hidden',String(i!==index));s.inert=i!==index;s.dataset.direction=direction;});prev.disabled=index===0;next.disabled=index===slides.length-1;document.querySelector('#page-status').textContent=`${String(index+1).padStart(2,'0')} / ${slides.length}`;detailsButton.disabled=!metadata[slides[index].id].html;document.querySelectorAll('[data-slide-target]').forEach((b,i)=>b.setAttribute('aria-current',String(i===index)));if(push&&location.hash!==`#${slides[index].id}`)history.pushState(null,'',`#${slides[index].id}`);fit();}
let tocSection='',tocGroup='';
slides.forEach((slide,index)=>{const entry=metadata[slide.id],grid=document.querySelector('#toc-grid');if(entry.part!==tocSection){const heading=document.createElement('h3');heading.className='toc-section-heading';heading.textContent=entry.part;grid.append(heading);tocSection=entry.part;tocGroup='';}if(slide.dataset.part==='2'&&entry.group!==tocGroup){const heading=document.createElement('h4');heading.className='toc-subgroup-heading';heading.textContent=entry.group;grid.append(heading);tocGroup=entry.group;}const b=document.createElement('button');b.type='button';b.dataset.slideTarget=slide.id;const span=document.createElement('span');span.textContent=String(index+1).padStart(2,'0');const label=document.createElement('div');label.textContent=metadata[slide.id].title;b.append(span,label);b.addEventListener('click',()=>{toc.close();show(index);});document.querySelector('#toc-grid').append(b);});
prev.addEventListener('click',()=>show(current-1));next.addEventListener('click',()=>show(current+1));
document.querySelector('#overview').addEventListener('click',()=>toc.showModal());
detailsButton.addEventListener('click',()=>{const entry=metadata[slides[current].id];document.querySelector('#detail-title').textContent=entry.title;document.querySelector('#detail-body').innerHTML=entry.html;detail.showModal();});
document.querySelectorAll('[data-close]').forEach(b=>b.addEventListener('click',()=>b.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(d=>d.addEventListener('click',e=>{if(e.target!==d)return;const r=d.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)d.close();}));
function openImage(src,caption){document.querySelector('#viewer-image').src=src;document.querySelector('#viewer-image').alt=caption;document.querySelector('#viewer-title').textContent=caption;viewer.showModal();}
document.querySelectorAll('.image-open').forEach(b=>b.addEventListener('click',()=>{const i=b.querySelector('img');openImage(i.src,i.alt);}));
document.querySelectorAll('[data-gallery]').forEach(b=>b.addEventListener('click',()=>openImage('assets/'+b.dataset.gallery,b.dataset.caption)));
document.addEventListener('click',e=>{const a=e.target.closest('a[href^="#"]');if(!a||a.classList.contains('skip'))return;const index=slides.findIndex(s=>'#'+s.id===a.getAttribute('href'));if(index>=0){e.preventDefault();show(index);}});
async function toggleFullscreen(){try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen();}catch{document.querySelector('#fullscreen').textContent='请用浏览器全屏';}}
document.querySelector('#fullscreen').addEventListener('click',toggleFullscreen);document.querySelector('#print-deck').addEventListener('click',()=>print());
document.querySelector('#copy-contact')?.addEventListener('click',async()=>{const status=document.querySelector('#copy-status');try{await navigator.clipboard.writeText('joyroll');status.textContent='已复制 joyroll';}catch{status.textContent='微信 / 钉钉账号：joyroll，可选中复制。';}});
addEventListener('keydown',e=>{if(document.querySelector('dialog[open]')||/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)||e.ctrlKey||e.metaKey||e.altKey)return;if(['ArrowRight','PageDown'].includes(e.key)||e.key===' '&&!e.target.closest('button,a')){e.preventDefault();show(current+1);}else if(['ArrowLeft','PageUp'].includes(e.key)){e.preventDefault();show(current-1);}else if(e.key==='Home'){e.preventDefault();show(0);}else if(e.key==='End'){e.preventDefault();show(slides.length-1);}else if(e.key.toLowerCase()==='f'){e.preventDefault();toggleFullscreen();}else if(e.key.toLowerCase()==='o'){e.preventDefault();toc.showModal();}});
let startX=0,startY=0,touchStarted=false;
deck.addEventListener('touchstart',e=>{if(e.touches.length!==1){touchStarted=false;return;}touchStarted=true;startX=e.touches[0].clientX;startY=e.touches[0].clientY;},{passive:true});
deck.addEventListener('touchend',e=>{if(!touchStarted||document.querySelector('dialog[open]'))return;touchStarted=false;const dx=e.changedTouches[0].clientX-startX,dy=e.changedTouches[0].clientY-startY;if(Math.abs(dx)>45&&Math.abs(dx)>Math.abs(dy)*1.5)show(current+(dx<0?1:-1));},{passive:true});
deck.addEventListener('touchcancel',()=>{touchStarted=false;});
let lastWheel=0;
deck.addEventListener('wheel',e=>{if(document.querySelector('dialog[open]')||Math.abs(e.deltaX)<Math.abs(e.deltaY)||Math.abs(e.deltaX)<20)return;e.preventDefault();const now=performance.now();if(now-lastWheel<550)return;lastWheel=now;show(current+(e.deltaX>0?1:-1));},{passive:false});
addEventListener('resize',fit);addEventListener('hashchange',()=>show(indexForHash(),false));addEventListener('popstate',()=>show(indexForHash(),false));
document.fonts.ready.then(fit);show(indexForHash(),false);
