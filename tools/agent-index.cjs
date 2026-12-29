'use strict'
const fs=require('node:fs'),bc=require('../compass.js')
const c=bc.valid(JSON.parse(fs.readFileSync('collection.json','utf8')))
const fresh=()=>({checks:{}})
let health=fs.existsSync('health.json')?JSON.parse(fs.readFileSync('health.json','utf8')):fresh()
const today=new Date().toISOString().slice(0,10)
const clean=s=>bc.compact(s,160).replace(/[\x60#<>\[\]{}|*]/g,' ').trim()
const ok=async x=>{
 // No dynamically resolved hosts, auth, credentials, redirects, URL queries or data from a private queue.
 const u=new URL(x.url)
 if(u.search||u.hash||u.port||!['github.com','numpy.org','habr.com','www.youtube.com','www.python.org','docs.python.org','scite.ai','arxiv.org','roadmap.sh','elicit.com','consensus.app','www.nvidia.com','www.coursera.org','www.scrapy.org','huggingface.co','pytorch.org','www.kaggle.com','seeing-theory.brown.edu','developer.mozilla.org','www.youtube-nocookie.com','www.freecodecamp.org','www.microsoft.com','www.openai.com','openai.com','www.tensorflow.org','www.youlearn.ai','onlook.com','www.figma.com'].includes(u.hostname))return
 const git=u.hostname==='github.com'&&/^\/[\w.-]+\/[\w.-]+\/?$/.test(u.pathname)
 const address=git?'https://api.github.com/repos'+u.pathname.replace(/\/$/,''):u.href
 try{
  const r=await fetch(address,{method:git?'GET':'HEAD',redirect:'manual',signal:AbortSignal.timeout(8500),headers:{'User-Agent':'BookmarkCore-link-check'}})
  if(r.ok)return git&&(await r.json()).archived?'archived':'ok'
  if([404,410].includes(r.status))return 'gone'
  if(r.status>=300&&r.status<400)return 'redirect'
  return 'blocked'
 }catch{return 'unavailable'}
}
async function build(){
 const {rows,tasks}=bc.library(c)
 const known=new Map(rows.map(r=>[r.id,r]))
 health.checks=Object.fromEntries(Object.entries(health.checks).filter(([id,x])=>known.get(id)?.url===x.url))
 if(process.argv.includes('--check-links')){
   let count=0
   for(const x of rows.filter(x=>x.url).sort((a,b)=>(health.checks[a.id]?.date||'').localeCompare(health.checks[b.id]?.date||''))){
    if(health.checks[x.id]?.date===today)continue
    const state=await ok(x)
    if(!state)continue
    health.checks[x.id]={date:today,url:x.url,state}
    if(++count>=12)break
    await new Promise(r=>setTimeout(r,550))
   }
   console.log('Checked',count)
 }
 const lib=bc.library(c,health)
 const byId=new Map(lib.rows.map(x=>[x.id,x]))
 const lines=['# BookmarkCore · коллекция находок','',
 'Снимок каталога · '+lib.updated+' · доступно для подбора '+lib.rows.length+' из '+c.resources.length+'. Состояние ссылки и проверка содержания учитываются отдельно.',
 '', '[Карта](https://ygalaxyy.github.io/GalaxyOS_BookMarkCore/) · [Поиск](https://ygalaxyy.github.io/GalaxyOS_BookMarkCore/find.html) · [Данные и оговорки](collection.json)','',
 'Здесь приведены описания источников без личной истории. Карточка сообщает о материале, выполнение и успешность работы инструмента требуют отдельной проверки.','',
 '## Маршруты','']
 for(const t of tasks){
   lines.push('- ['+clean(t.title)+'](https://ygalaxyy.github.io/GalaxyOS_BookMarkCore/?task='+t.id+') · '+t.steps.map(s=>clean(s.title)).join(' → '))
 }
 const sections={study:'Учёба и исследования',dev:'Разработка',ai:'Искусственный интеллект',prompts:'Промпты и шаблоны',osint:'Поиск и открытые источники',apk:'Мобильные приложения',prog:'Программирование',sys:'Инструменты',ideas:'Идеи',fun:'Другое'}
 for(const [code,title] of Object.entries(sections)){
  const list=[...byId.values()].filter(x=>x.section===code)
  if(!list.length)continue
  lines.push('','## '+title,'')
  for(const r of list.sort((a,b)=>b.keys.length-a.keys.length)){
    const label=r.id+' · '+clean(r.title)+(r.unconfirmed?' · требует проверки':['gone','archived'].includes(r.state)?' · архив':'')
    lines.push('- ['+label+']('+encodeURI(r.unconfirmed||['gone','archived'].includes(r.state)?r.card:r.url||r.card).replace(/\(/g,'%28').replace(/\)/g,'%29')+')'+(r.keys.length?' · '+r.keys.join(', '):'')+' — '+clean(r.summary).split('. ')[0]+'.')
  }
 }
 fs.writeFileSync('B.md',lines.join('\n')+'\n')
 fs.writeFileSync('health.json',JSON.stringify(health,null,2)+'\n')
}
build().catch(e=>{console.error(e.message);process.exitCode=1})
