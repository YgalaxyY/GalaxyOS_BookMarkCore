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
// Exchange public catalogue identifiers only. The fragment never enters an HTTP request.
const BASE='bookmarkcore.synced.v1',PENDING='bookmarkcore.exchange.v1'
const publicIds=lib.rows.map(x=>x.id).filter(id=>favorite(id)&&/^(?:BMC-\d{4,8}|AUTO-[a-f0-9]{12,64})$/.test(id))
const code=id=>id.startsWith('BMC-')?'b'+id.slice(4):'a'+id.slice(5)
const selected=()=>{const saved=new Set(read(FAV,[]));return publicIds.filter(id=>saved.has(favorite(id)))}
const bridge=document.createElement('div')
bridge.className='bcl'
const menu=document.createElement('div');menu.className='bcl-toolbar'
const sync=document.createElement('button');sync.type='button';sync.textContent='Обмен с Obsidian'
const status=document.createElement('div');status.className='bcl-muted';status.setAttribute('role','status')
menu.append(sync);bridge.append(menu,status);host.before(bridge)
const fragment=location.hash
const starsMode=fragment==='#favorites'||fragment.startsWith('#bc1=')
if(fragment.startsWith('#bc1=')){
 history.replaceState(null,'',location.pathname+location.search)
 try{
   const [nonce,list,extra]=fragment.slice(5).split('~')
   const pending=read(PENDING,{})
   if(!/^[0-9a-f]{32}$/.test(nonce)||pending.nonce!==nonce||typeof list!=='string'||list.length>6400||
      !Array.isArray(pending.selected)||Date.now()-pending.at>900000||extra!==undefined)throw Error('request')
   const received=new Set(list?list.split(','):[]),known=new Set(publicIds.map(code))
   if([...received].some(s=>!known.has(s)))throw Error('invalid id')
   const start=new Set(pending.selected),saved=new Set(read(FAV,[])),latest=new Set(selected()),baseline=[]
   for(const id of publicIds){
     const yes=received.has(code(id))
     if(yes)baseline.push(id)
     // Do not undo local edits made during the round trip.
     if(start.has(id)!==latest.has(id))continue
     if(yes)saved.add(favorite(id));else saved.delete(favorite(id))
   }
   localStorage.setItem(FAV,JSON.stringify([...saved]))
   localStorage.setItem(BASE,JSON.stringify(baseline))
   localStorage.removeItem(PENDING)
   status.textContent='Звёзды объединены · '+selected().length+'. Снова нажми «Обмен» после изменений в браузере.'
 }catch{status.textContent='Обмен не завершён. Начни его в этом браузере. Избранное сохранено.'}
}
sync.onclick=()=>{
 try{
   const nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')
   const current=selected(),before=new Set(read(BASE,[])),now=new Set(current)
   const add=current.filter(id=>!before.has(id)).map(code).join(',')
   const del=publicIds.filter(id=>before.has(id)&&!now.has(id)).map(code).join(',')
   if(add.length+del.length>6400)throw Error('size')
   localStorage.setItem(PENDING,JSON.stringify({nonce,selected:current,at:Date.now()}))
   status.textContent='Подтверди изменения в Obsidian и вернись из него в этот же браузер.'
   location.href='obsidian://bookmarkcore?mode=exchange&nonce='+nonce+'&add='+add+'&del='+del
 }catch{status.textContent='Проверь доступ к локальному хранилищу браузера.'}
}
window.addEventListener('storage',e=>{if(e.key===PENDING&&!e.newValue)status.textContent='Обмен завершён в другой вкладке.'})
const feedback=load()
const ui=BCMount(host,BCCompass,lib,{feedback,mode:starsMode?'star':'search',source:'Открытый каталог',save(id,next,prev){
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
