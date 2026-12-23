'use strict';
const LANG_ALIAS={zh:'zh','zh-cn':'zh','zh-hans':'zh',cn:'zh',en:'en','en-us':'en','en-gb':'en',ja:'ja',jp:'ja','ja-jp':'ja',ko:'ko',kr:'ko','ko-kr':'ko'};
const currentLang=(document.documentElement.dataset.lang||'zh').toLowerCase();
const assetBase=document.documentElement.dataset.assetBase||'';
const UI_STRINGS={
  zh:{fullscreenFallback:'请用浏览器全屏',copied:'已复制 joyroll',copyFallback:'微信 / 钉钉账号：joyroll，可选中复制。',pageLabel:(i,n)=>`第 ${i} 页，共 ${n} 页`},
  en:{fullscreenFallback:'Use browser fullscreen',copied:'Copied: joyroll',copyFallback:'WeChat / DingTalk ID: joyroll (select to copy).',pageLabel:(i,n)=>`Slide ${i} of ${n}`},
  ja:{fullscreenFallback:'ブラウザで全画面表示',copied:'joyroll をコピーしました',copyFallback:'WeChat / DingTalk ID：joyroll（選択してコピーしてください）',pageLabel:(i,n)=>`${n}ページ中 ${i}ページ目`},
  ko:{fullscreenFallback:'브라우저 전체 화면 사용',copied:'joyroll 복사됨',copyFallback:'WeChat / DingTalk ID: joyroll (선택하여 복사하세요).',pageLabel:(i,n)=>`총 ${n}페이지 중 ${i}페이지`}
};
const ui=UI_STRINGS[currentLang]||UI_STRINGS.zh;
const langLinks=[...document.querySelectorAll('.lang-switch a[data-lang]')];
langLinks.forEach(a=>{a.dataset.baseHref=(a.getAttribute('href')||'./').split('#')[0];});
(function handleLangQuery(){
  const params=new URLSearchParams(location.search);
  const raw=params.get('lang');
  if(!raw)return;
  const target=LANG_ALIAS[raw.trim().toLowerCase()];
  if(!target||target===currentLang)return;
  const link=langLinks.find(a=>a.dataset.lang===target);
  if(!link)return;
  params.delete('lang');
  const qs=params.toString();
  const dest=`${link.dataset.baseHref}${qs?'?'+qs:''}${location.hash}`;
  location.replace(dest);
})();
const slides=[...document.querySelectorAll('.slide')];
const deck=document.querySelector('#deck');
const metadata=JSON.parse(document.querySelector('#deck-content').textContent);
const toc=document.querySelector('#toc'),detail=document.querySelector('#detail-dialog'),viewer=document.querySelector('#viewer');
const prev=document.querySelector('#prev'),next=document.querySelector('#next'),detailsButton=document.querySelector('#details');
let current=0;
function fit(){
  const controls=document.querySelector('#controls').getBoundingClientRect().height;
  deck.style.setProperty('--controls-h',`${controls}px`);
  const scale=Math.min(innerWidth/1600,(innerHeight-controls)/900);
  deck.style.setProperty('--scale',Math.max(.1,scale));
}
function indexForHash(){
  const id=decodeURIComponent(location.hash.slice(1)).replace(/^participation$/,'scale');
  const i=slides.findIndex(s=>s.id===id);
  if(i>=0)return i;
  const num=Number(id);
  return Number.isInteger(num)&&num>=1&&num<=slides.length?num-1:0;
}
function updateLangLinks(slideId){
  langLinks.forEach(a=>{
    a.setAttribute('href',`${a.dataset.baseHref}#${slideId}`);
  });
}
function show(index,push=true){
  index=Math.max(0,Math.min(slides.length-1,index));
  const direction=index<current?'back':'forward';
  current=index;
  const slideId=slides[index].id;
  slides.forEach((s,i)=>{
    s.classList.toggle('active',i===index);
    s.setAttribute('aria-hidden',String(i!==index));
    s.inert=i!==index;
    s.dataset.direction=direction;
  });
  prev.disabled=index===0;
  next.disabled=index===slides.length-1;
  const statusEl=document.querySelector('#page-status');
  statusEl.textContent=`${String(index+1).padStart(2,'0')} / ${slides.length}`;
  statusEl.setAttribute('aria-label',ui.pageLabel(index+1,slides.length));
  detailsButton.disabled=!metadata[slideId].html;
  document.querySelectorAll('[data-slide-target]').forEach((b,i)=>b.setAttribute('aria-current',String(i===index)));
  updateLangLinks(slideId);
  if(push&&location.hash!==`#${slideId}`)history.pushState(null,'',`#${slideId}`);
  fit();
}
langLinks.forEach(a=>{
  a.addEventListener('click',e=>{
    if(a.dataset.lang===currentLang){e.preventDefault();return;}
    const slideId=slides[current]?.id;
    if(slideId)a.setAttribute('href',`${a.dataset.baseHref}#${slideId}`);
  });
});
let tocSection='',tocGroup='';
slides.forEach((slide,index)=>{
  const entry=metadata[slide.id],grid=document.querySelector('#toc-grid');
  if(entry.part!==tocSection){
    const heading=document.createElement('h3');
    heading.className='toc-section-heading';
    heading.textContent=entry.part;
    grid.append(heading);
    tocSection=entry.part;
    tocGroup='';
  }
  if(slide.dataset.part==='2'&&entry.group!==tocGroup){
    const heading=document.createElement('h4');
    heading.className='toc-subgroup-heading';
    heading.textContent=entry.group;
    grid.append(heading);
    tocGroup=entry.group;
  }
  const b=document.createElement('button');
  b.type='button';
  b.dataset.slideTarget=slide.id;
  const span=document.createElement('span');
  span.textContent=String(index+1).padStart(2,'0');
  const label=document.createElement('div');
  label.textContent=metadata[slide.id].title;
  b.append(span,label);
  b.addEventListener('click',()=>{toc.close();show(index);});
  document.querySelector('#toc-grid').append(b);
});
prev.addEventListener('click',()=>show(current-1));
next.addEventListener('click',()=>show(current+1));
document.querySelector('#overview').addEventListener('click',()=>toc.showModal());
detailsButton.addEventListener('click',()=>{
  const entry=metadata[slides[current].id];
  document.querySelector('#detail-title').textContent=entry.title;
  document.querySelector('#detail-body').innerHTML=entry.html;
  detail.showModal();
});
document.querySelectorAll('[data-close]').forEach(b=>b.addEventListener('click',()=>b.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(d=>d.addEventListener('click',e=>{
  if(e.target!==d)return;
  const r=d.getBoundingClientRect();
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)d.close();
}));
// Share the deck's accessible dialog. Videos are downloaded only after a click.
const jyImages=[...document.querySelectorAll('[data-jy-image]')];
const jyVideo=document.createElement('video');
const jyPhoto=document.querySelector('#viewer-image');
const jyTitle=document.querySelector('#viewer-title');
const jyBefore=document.createElement('button'),jyAfter=document.createElement('button');
const jyArrows={zh:['上一张','下一张'],en:['Previous image','Next image'],ja:['前の画像','次の画像'],ko:['이전 사진','다음 사진']};
let jyImageIndex=-1;
jyVideo.controls=true;
jyVideo.playsInline=true;
jyVideo.preload='none';
jyVideo.className='jy-viewer-film';
jyVideo.hidden=true;
viewer.append(jyVideo);
[jyBefore,jyAfter].forEach((btn,i)=>{
  btn.type='button';
  btn.hidden=true;
  btn.textContent=i?'›':'‹';
  btn.setAttribute('aria-label',(jyArrows[currentLang]||jyArrows.zh)[i]);
  btn.onclick=()=>jyShowImage(jyImageIndex+(i?1:-1));
});
jyTitle.after(jyBefore,jyAfter);
function jyShowImage(index){
  jyImageIndex=(index+jyImages.length)%jyImages.length;
  const target=jyImages[jyImageIndex];
  viewer.classList.add('jy-viewer');
  viewer.classList.remove('jy-zoom');
  viewer.scrollTo(0,0);
  jyBefore.hidden=jyAfter.hidden=false;
  openImage(assetBase+'assets/jianying/'+target.dataset.jyImage,target.title);
}
jyImages.forEach((btn,i)=>btn.addEventListener('click',()=>jyShowImage(i)));
viewer.addEventListener('keydown',event=>{
  if(jyImageIndex<0||!['ArrowLeft','ArrowRight'].includes(event.key))return;
  event.preventDefault();
  jyShowImage(jyImageIndex+(event.key==='ArrowLeft'?-1:1));
});
jyPhoto.addEventListener('click',()=>{
  if(jyImageIndex>=0)viewer.classList.toggle('jy-zoom');
});
document.querySelectorAll('[data-jy-video]').forEach(btn=>btn.addEventListener('click',()=>{
  jyTitle.textContent=btn.textContent.trim();
  jyVideo.setAttribute('aria-label',jyTitle.textContent);
  jyPhoto.hidden=true;
  jyVideo.hidden=false;
  viewer.classList.add('jy-viewer');
  jyVideo.src=assetBase+'assets/jianying/'+btn.dataset.jyVideo;
  viewer.showModal();
  jyVideo.play().catch(()=>{}); // Native controls remain available if autoplay is blocked.
}));
viewer.addEventListener('close',()=>{
  if(!viewer.classList.contains('jy-viewer'))return;
  if(!jyVideo.hidden){
    jyVideo.pause();
    jyVideo.removeAttribute('src');
    jyVideo.load();
    jyVideo.hidden=true;
  }
  jyPhoto.hidden=false;
  jyPhoto.removeAttribute('src');
  jyBefore.hidden=jyAfter.hidden=true;
  jyImageIndex=-1;
  viewer.classList.remove('jy-viewer','jy-zoom');
});
function jyDismiss(){if(viewer.open&&viewer.classList.contains('jy-viewer'))viewer.close()}
addEventListener('hashchange',jyDismiss);
addEventListener('pagehide',jyDismiss);


function openImage(src,caption){
  document.querySelector('#viewer-image').src=src;
  document.querySelector('#viewer-image').alt=caption;
  document.querySelector('#viewer-title').textContent=caption;
  viewer.showModal();
}
document.querySelectorAll('.image-open').forEach(b=>b.addEventListener('click',()=>{
  const i=b.querySelector('img');
  openImage(i.src,i.alt);
}));
document.querySelectorAll('[data-gallery]').forEach(b=>b.addEventListener('click',()=>openImage(assetBase+'assets/'+b.dataset.gallery,b.dataset.caption)));
document.addEventListener('click',e=>{
  const a=e.target.closest('a[href^="#"]');
  if(!a||a.classList.contains('skip'))return;
  const index=slides.findIndex(s=>'#'+s.id===a.getAttribute('href'));
  if(index>=0){e.preventDefault();show(index);}
});
async function toggleFullscreen(){
  try{
    if(document.fullscreenElement)await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  }catch{
    document.querySelector('#fullscreen').textContent=ui.fullscreenFallback;
  }
}
document.querySelector('#fullscreen').addEventListener('click',toggleFullscreen);
document.querySelector('#print-deck').addEventListener('click',()=>print());
document.querySelector('#copy-contact')?.addEventListener('click',async()=>{
  const status=document.querySelector('#copy-status');
  try{
    await navigator.clipboard.writeText('joyroll');
    status.textContent=ui.copied;
  }catch{
    status.textContent=ui.copyFallback;
  }
});
addEventListener('keydown',e=>{
  if(document.querySelector('dialog[open]')||/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)||e.ctrlKey||e.metaKey||e.altKey)return;
  if(['ArrowRight','PageDown'].includes(e.key)||e.key===' '&&!e.target.closest('button,a')){e.preventDefault();show(current+1);}
  else if(['ArrowLeft','PageUp'].includes(e.key)){e.preventDefault();show(current-1);}
  else if(e.key==='Home'){e.preventDefault();show(0);}
  else if(e.key==='End'){e.preventDefault();show(slides.length-1);}
  else if(e.key.toLowerCase()==='f'){e.preventDefault();toggleFullscreen();}
  else if(e.key.toLowerCase()==='o'){e.preventDefault();toc.showModal();}
});
let startX=0,startY=0,touchStarted=false;
deck.addEventListener('touchstart',e=>{if(e.touches.length!==1){touchStarted=false;return;}touchStarted=true;startX=e.touches[0].clientX;startY=e.touches[0].clientY;},{passive:true});
deck.addEventListener('touchend',e=>{if(!touchStarted||document.querySelector('dialog[open]'))return;touchStarted=false;const dx=e.changedTouches[0].clientX-startX,dy=e.changedTouches[0].clientY-startY;if(Math.abs(dx)>45&&Math.abs(dx)>Math.abs(dy)*1.5)show(current+(dx<0?1:-1));},{passive:true});
deck.addEventListener('touchcancel',()=>{touchStarted=false;});
let lastWheel=0;
deck.addEventListener('wheel',e=>{if(document.querySelector('dialog[open]')||Math.abs(e.deltaX)<Math.abs(e.deltaY)||Math.abs(e.deltaX)<20)return;e.preventDefault();const now=performance.now();if(now-lastWheel<550)return;lastWheel=now;show(current+(e.deltaX>0?1:-1));},{passive:false});
addEventListener('resize',fit);
addEventListener('hashchange',()=>show(indexForHash(),false));
addEventListener('popstate',()=>show(indexForHash(),false));
document.fonts.ready.then(fit);
show(indexForHash(),false);
