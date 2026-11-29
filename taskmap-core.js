(function(root){
'use strict';
const search=typeof module!=='undefined'&&module.exports?require('./search-core.js'):root.BookmarkSearch;
function normalize(value){return String(value||'').normalize('NFKC').toLowerCase().replace(/ё/g,'е').replace(/\s+/g,' ').trim();}
function stableId(text){let a=2166136261,b=5381;for(const c of text){a=Math.imul(a^c.codePointAt(0),16777619);b=Math.imul(b,33)^c.codePointAt(0);}return 'r-'+(a>>>0).toString(36)+'-'+(b>>>0).toString(36);}
function safeUrl(value){try{const u=new URL(value);return /^https?:$/.test(u.protocol)&&!u.username&&!u.password;}catch{return false;}}
function typeOf(resource){const urls=resource.urls||[];if(resource.prompt)return 'prompt';if(!urls.length)return 'note';if(urls.some(u=>/github\.com|gitlab\.com/i.test(u)))return 'repository';if(urls.some(u=>/youtu\.be|youtube\.com|vimeo\.com/i.test(u)))return 'video';if(urls.some(u=>/habr\.com|\.pdf(?:[?#]|$)|\/docs?\/|\.md(?:[?#]|$)|arxiv\.org|bearblog\.dev/i.test(u)))return 'article';return 'service';}
function validChoice(value,choices,fallback='all'){return choices.includes(value)?value:fallback;}
function scopeMatches(resource,scope){return scope==='all'||scope==='review'&&resource.review_state==='needs_review'||scope==='archive'&&Boolean(resource.archive_reason)||scope==='current'&&!resource.archive_reason&&resource.review_state!=='needs_review';}
function visible(resource,state,score){return score>=0&&(state.category==='all'||state.category===resource.section)&&(state.type==='all'||state.type===resource.type)&&(state.source==='all'||resource.domains.includes(state.source))&&scopeMatches(resource,state.scope)&&(!state.saved||state.favoriteIds.has(resource.favoriteId))&&(!state.task||state.taskIds.has(resource.bmcId));}
function select(resources,state){return resources.map(resource=>({resource,score:search.score(resource,state.query)})).filter(item=>visible(item.resource,state,item.score)).sort((a,b)=>state.sort==='az'?a.resource.title.localeCompare(b.resource.title,'ru'):state.sort==='catalog'?a.resource.ordinal-b.resource.ordinal:b.score-a.score||a.resource.ordinal-b.resource.ordinal).map(item=>item.resource);}
function taskMatches(task,query){const stop=new Set(['хочу','мне','для','и','как','нужно','на','по','в','с','помоги','пожалуйста','сделать','найти','создать']);const terms=normalize(query).split(/[^\p{L}\p{N}-]+/u).filter(t=>t&&!stop.has(t));if(!terms.length)return true;if(terms.some(t=>/^(?:науч|учить|учиться|обуч)/.test(t)))return task.id==='study';const corpus=normalize([task.title,task.short,task.summary,...task.keywords].join(' '));return terms.every(t=>corpus.includes(t)||t.length>=5&&corpus.includes(t.slice(0,-1)));}
function routeResources(task){return new Set([...task.recommended.map(r=>r.id),...task.steps.flatMap(s=>s.resources)]);}
function stepPreviewIds(ids,guide,limit=4){const curated=ids.filter(id=>!guide.get(id)?.automated),automatic=ids.filter(id=>guide.get(id)?.automated).reverse();return automatic.length?[...curated.slice(0,2),...automatic].slice(0,limit):curated.slice(0,limit);}
async function loadCollection(fetcher=(...args)=>fetch(...args)){
 const response=await fetcher('collection.json',{cache:'no-cache'});let collection;
 if(response.ok)collection=await response.json();else if(response.status===404){const [a,b]=await Promise.all([fetcher('resource-guide.json',{cache:'no-cache'}),fetcher('task-routes.json',{cache:'no-cache'})]);if(!a.ok||!b.ok)throw Error('Collection unavailable');collection={resources:(await a.json()).resources,tasks:(await b.json()).tasks};}else throw Error('Collection unavailable');
 if(!Array.isArray(collection.resources)||!Array.isArray(collection.tasks)||collection.tasks.length!==8||new Set(collection.resources.map(r=>r.id)).size!==collection.resources.length)throw Error('Invalid collection');
 const known=new Set(collection.resources.map(r=>r.id));for(const task of collection.tasks)for(const id of routeResources(task))if(!known.has(id))throw Error('Incomplete collection');return collection;
}
const api={normalize,stableId,safeUrl,typeOf,validChoice,select,taskMatches,routeResources,stepPreviewIds,loadCollection};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.BookmarkNavigator=api;
})(typeof window!=='undefined'?window:globalThis);
