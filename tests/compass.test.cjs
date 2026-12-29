const test=require('node:test'),assert=require('node:assert/strict'),bc=require('../compass.js'),c=require('../collection.json')
const l=bc.library(c)
test('full collection covers tools, apps, services and prompts independently of lessons',()=>{
 assert.equal(l.rows.length,c.resources.length)
 for(const [q,n] of [['ютуб на расте','0175'],['YouTube на Rust','0175'],['PimEyes','0191'],['сервис по распознаванию лиц','0191'],['промт для английского','0060'],['промпт для собеседования','0062']]){
  assert.equal(bc.search(l,q).items[0]?.id,'BMC-'+n,q)
 }
 assert.ok(l.rows.find(x=>x.id==='BMC-0191').collections.includes('Сервисы'))
 assert.ok(l.rows.find(x=>x.id==='BMC-0175').collections.includes('Приложения'))
})
test('natural language, not just exact search',()=>{
 for(const [q,id] of Object.entries({'Чем проверить стиль кода Python':'AUTO-40c2c54a4c6490e8e3','Хочу понять векторы для нейросетей':'BMC-0105','Кто цитирует статью':'BMC-0079','Как улучшить память Ауми':'BMC-0145','подготовка к техническим интервью':'BMC-0216'})){
  const r=bc.search(l,q)
  assert.equal(r.items[0]?.id,id)
  assert.ok(r.items.length<=3&&r.route.steps.length>1)
 }
})
test('negative, private, hostile or invalid inputs',()=>{
 for(const q of ['исправь опечатку','привет','xxxx непонятное zz','пароль: пример Python','test@example.org векторы','sql оконные функции'])
  assert.equal(bc.search(l,q).items.length,0)
 for(const url of ['http://a.ru','javascript:alert(1)','https://user@example.org','https://site.example/?key=123'])assert.equal(bc.link(url),'')
 assert.throws(()=>bc.library({...c,resources:c.resources.concat(c.resources[0])}))
})
test('personal feedback changes order without rewriting public data',()=>{
 const before=JSON.stringify(c)
 const first=bc.search(l,'векторы').items[0]
 const f={[first.id]:{later:true,star:true,vote:1}}
 assert.ok(bc.search(l,'векторы',{feedback:f}).items[0].score>first.score)
 assert.equal(bc.revisit(l,f)[0].id,first.id)
 const hidden=bc.library(c,{checks:{[first.id]:{url:first.url,state:'archived'}}})
 assert.ok(!bc.search(hidden,'векторы').items.find(x=>x.id===first.id))
 const text=bc.handoff(bc.search(l,'векторы',{feedback:f}))
 assert.match(text,/BMC-0105/);assert.ok(!text.includes('помогло раньше'))
 assert.equal(JSON.stringify(c),before)
})
