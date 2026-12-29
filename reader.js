/* Pure DOM view for the site and the Obsidian modal. No automatic navigation or uploads. */
(function(root){
'use strict'
function mount(host,bc,lib,opts={}){
 const doc=host.ownerDocument
 const el=(parent,tag,cls='',text='')=>{const e=doc.createElement(tag);e.className=cls;e.textContent=text;parent.append(e);return e}
 const button=(p,s,fn,cls='')=>{const b=el(p,'button',cls,s);b.type='button';b.onclick=fn;return b}
 const link=(p,s,url,cls='')=>{const a=el(p,'a',cls,s);a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a}
 const feedback=opts.feedback||Object.create(null)
 let mode=opts.mode||'search',more=6,library=lib
 host.replaceChildren()
 const view=el(host,'div','bcl')
 const meta=el(view,'div','bcl-meta')
 const form=el(view,'form','bcl-search')
 const icon=el(form,'span','bcl-glass');icon.setAttribute('aria-hidden','true')
 const field=el(form,'input','bcl-input')
 field.placeholder='Название, идея или задача, например «YouTube на Rust»';field.setAttribute('aria-label','Задача или понятие')
 field.type='search';field.autocomplete='off';field.maxLength=300;field.value=opts.query||''
 const run=button(form,'Найти',()=>{mode='search';draw()},'bcl-cta')
 form.onsubmit=e=>{e.preventDefault();run.click()}
 field.oninput=()=>{mode='search';draw()}
 const chips=el(view,'div','bcl-strip')
 const collections=new Map()
 for(const text of ['Промпты','Приложения','Сервисы','Видео','Игры','Идеи','Проекты','Учёба']){
   collections.set(text,button(chips,text,()=>{field.value='';mode=mode===text?'search':text;more=6;draw()}))
 }
 const toolbar=el(view,'div','bcl-toolbar')
 const tabs=new Map()
 for(const [k,v] of [['search','Подбор'],['star','Избранное'],['later','На потом'],['all','Все']]){
   tabs.set(k,button(toolbar,v,()=>{mode=k;more=6;draw()}))
 }
 const status=el(view,'div','bcl-status');status.setAttribute('role','status')
 const content=el(view,'div','bcl-content')
 const foot=el(view,'p','bcl-muted',opts.privacy||'Запросы и оценки остаются в браузере. Для переноса звёзд нажми «Обмен с Obsidian».')
 function change(id,patch){
   const prev=feedback[id]||{}
   const next={...prev,...patch}
   try{opts.save?.(id,next,prev);feedback[id]=next;return true}
   catch{status.textContent='Не удалось сохранить отметку. Проверь локальное хранилище.';return false}
 }
 const health={ok:'Ссылка доступна',blocked:'Проверка ограничена',gone:'Страница не найдена',archived:'Проект в архиве',redirect:'Есть перенаправление',unavailable:'Сайт не ответил'}
 function draw(){
   meta.textContent=library.rows.length+' карточек для подбора  ·  '+library.updated+(opts.source?'  ·  '+opts.source:'')
   for(const [key,b]of collections)b.setAttribute('aria-pressed',String(key===mode))
   for(const [key,b]of tabs)b.setAttribute('aria-pressed',String(key===mode))
   const q=field.value.trim()
   let results={items:[],route:null}
   if(mode==='search'){
     if(q)results=bc.search(library,q,{feedback})
     else results.items=bc.revisit(library,feedback)
   }else results.items=library.rows.filter(x=>mode==='all'||x.collections?.includes(mode)||feedback[x.id]?.[mode])
   const items=results.items
   content.replaceChildren()
   status.textContent=items.length?(mode==='search'?(q?'Нашлось в коллекции':'Вернуться к находкам'):(collections.has(mode)?mode:'Материалов')+' · '+items.length):
      mode==='star'?'Здесь появятся материалы со звездой.':mode==='later'?'Нажми «На потом» у нужной карточки.':'Уверенного совпадения нет. Попробуй другое понятие или открой полный каталог.'
   const route=results.route
   if(route){
     const box=el(content,'details','bcl-path')
     el(box,'summary','',route.title+' · '+route.steps.length+' шага')
     const steps=el(box,'ol')
     for(const s of route.steps){
      const li=el(steps,'li')
      el(li,'strong','',s.title)
      el(li,'div','',s.action)
      el(li,'small','','Проверка · '+s.check)
      if(s.refs.length)el(li,'small','','Материалы · '+s.refs.join(', '))
     }
     link(box,'Открыть маршрут ↗',route.url)
   }
   for(const x of items.slice(0,more)){
     const f=feedback[x.id]||{}
     const card=el(content,'article','bcl-card')
     const first=el(card,'div','bcl-row')
     el(first,'span','bcl-tag',(x.why||x.keys||[]).slice(0,2).join(' · ')||x.id)
     const star=button(first,f.star?'★':'☆',()=>{if(change(x.id,{star:!f.star}))draw()},'bcl-star')
     star.setAttribute('aria-label',(f.star?'Убрать из избранного · ':'В избранное · ')+x.title);star.setAttribute('aria-pressed',String(!!f.star))
     const title=el(card,'h3','bcl-title')
     const open=link(title,x.title+' ↗',x.url||x.card)
     open.onclick=()=>{change(x.id,{opened:Date.now()})}
     el(card,'p','bcl-desc',x.summary)
     if(x.unconfirmed)el(card,'small','bcl-muted','Описание требует проверки')
     if(x.collections?.includes('Промпты')&&x.url)link(card,'Карточка с промптом ↗',x.card)
     if(opts.related)opts.related(card,x)
     const detail=el(card,'details','bcl-about')
     el(detail,'summary','','Ограничения и проверка')
     for(const s of [x.detail,x.caveat,x.scope])if(s)el(detail,'p','',s)
     el(detail,'div','bcl-muted','Разбор · '+(x.review||'дата неизвестна')+' · '+(health[x.state]||'Доступность не проверена')+' '+x.checked)
     link(detail,'Карточка '+x.id+' ↗',x.card)
     const actions=el(card,'div','bcl-actions')
     const toggle=(label,active,patch)=>{const b=button(actions,label,()=>{if(change(x.id,patch))draw()});b.setAttribute('aria-pressed',String(!!active))}
     toggle(f.later?'Отложено':'На потом',f.later,{later:!f.later})
     toggle('Помогло',f.vote===1,{vote:f.vote===1?0:1})
     toggle('Не подошло',f.vote===-1,{vote:f.vote===-1?0:-1})
     button(actions,'Для Ауми',()=>copy({items:[x],route}))
   }
   if(items.length>more)button(content,'Ещё материалы',()=>{more+=9;draw()})
   if(items.length>1&&mode==='search')button(content,'Скопировать подборку для Ауми',()=>copy(results),'bcl-cta')
   foot.hidden=false
 }
 async function copy(data){
   const text=bc.handoff(data)
   try{await navigator.clipboard.writeText(text);status.textContent='Скопированы только открытые материалы. Вставь в нужный чат.'}
   catch{const box=el(content,'textarea','bcl-fallback');box.readOnly=true;box.value=text;box.focus();box.select();status.textContent='Скопируй выделенный текст.'}
 }
 draw()
 return {refresh(fresh,source){library=fresh;opts.source=source;draw()},field}
}
if(typeof module==='object'&&module.exports)module.exports=mount
else root.BCMount=mount
})(globalThis)
