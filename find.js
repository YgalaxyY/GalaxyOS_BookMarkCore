'use strict'
;(async()=>{
const host=document.getElementById('finder'),nav=window.BookmarkNavigator
const [data,markup,checks]=await Promise.all([
 nav.loadCollection(),fetch('index.html',{cache:'no-cache'}).then(r=>r.text()),
 fetch('https://raw.githubusercontent.com/YgalaxyY/GalaxyOS_BookMarkCore/main/health.json',{referrerPolicy:'no-referrer'}).then(r=>r.json()).catch(()=>({}))])
const doc=new DOMParser().parseFromString(markup,'text/html')
const seeds=new Map()
for(const card of (doc.querySelector('#resource-source')?.content||doc).querySelectorAll('.glass-card[data-bmc-id]')){
 const title=card.querySelector('h3')?.textContent.replace(/\s+/g,' ').trim()
 if(!title)continue
 const first=[...card.querySelectorAll('a[href]')].map(a=>a.getAttribute('href')).find(nav.safeUrl)
 const prompt=card.querySelector('[id$="-text"]')?.textContent||[...card.querySelectorAll('xmp,pre')].map(p=>p.textContent).join(' ')
 seeds.set(card.dataset.bmcId,nav.stableId(card.dataset.favoriteSeed||title+'\n'+(first||prompt)))
}
const favorite=id=>id.startsWith('AUTO-')?nav.stableId('AUTO\n'+id):seeds.get(id)
const KEY='bookmarkcore.preferences.v1',FAV='bookmarkcore.favorites.v1'
function read(k,def){try{return JSON.parse(localStorage.getItem(k))||def}catch{return def}}
const lib=BCCompass.library(data,checks)
const load=()=>{
 const votes=read(KEY,{}),favs=new Set(read(FAV,[]))
 return Object.fromEntries(lib.rows.map(x=>[x.id,{...votes[x.id],star:favs.has(favorite(x.id))}]))
}
const feedback=load()
const ui=BCMount(host,BCCompass,lib,{feedback,source:'Открытый каталог',save(id,next,prev){
 if(next.star!==prev.star){
  const key=favorite(id)
  if(!key)throw Error('missing card')
  const current=new Set(read(FAV,[]))
  if(next.star)current.add(key);else current.delete(key)
  localStorage.setItem(FAV,JSON.stringify([...current]))
 }else{
  const {star,...row}=next
  localStorage.setItem(KEY,JSON.stringify({...read(KEY,{}),[id]:row}))
 }
}})
window.addEventListener('storage',e=>{if([KEY,FAV].includes(e.key)){Object.assign(feedback,load());ui.refresh(lib,'Открытый каталог')}})
})().catch(()=>{document.getElementById('finder').textContent='Не удалось загрузить подборку. Открой каталог или попробуй ещё раз.'})
