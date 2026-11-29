"""Merge one reviewed link into the live site in one non-forced Git commit."""
from datetime import datetime,timezone
from pathlib import Path
import hashlib,html,json,re,time
from curation_queue import canonical_url,public_candidate
from catalog_parser import CatalogParser

class _CardLocations(CatalogParser):
    def __init__(self,text):
        self.text=text;self.starts=[0]+[m.end() for m in re.finditer('\n',text)];self.locations=[];self.start=None;self.identity=None
        super().__init__();self.feed(text)
    def character_offset(self):line,column=self.getpos();return self.starts[line-1]+column
    def handle_starttag(self,tag,attrs):
        if self.card is None and tag=='div' and 'glass-card' in dict(attrs).get('class','').split():self.start=self.character_offset();self.identity=dict(attrs).get('data-bmc-id')
        super().handle_starttag(tag,attrs)
    def handle_endtag(self,tag):
        was=self.card is not None;super().handle_endtag(tag)
        if was and self.card is None:self.locations.append((self.identity,self.start,self.character_offset()+len('</div>')))

PATHS=('index.html','resource-guide.json','task-routes.json','collection.json')
def dumps(value):return json.dumps(value,ensure_ascii=False,indent=2)
def collection_from(guide,routes):
    return {'schema':1,'updated_at':datetime.now(timezone.utc).isoformat(),'resources':guide['resources'],'tasks':routes['tasks']}

def apply_decision(files,decision):
    if decision['state'] in {'rejected','discarded','needs_review'} or not decision.get('record'):return {},{'state':decision['state']}
    guide=json.loads(files['resource-guide.json']);routes=json.loads(files['task-routes.json']);record=dict(decision['record']);index=files['index.html']
    if any(not public_candidate(url) for url in record['urls']):raise ValueError('Private URL in publication')
    keys={canonical_url(url) for url in record['urls']}
    existing=next((r for r in guide['resources'] if any(canonical_url(url) in keys for url in r.get('urls',[]))),None)
    if existing and not existing.get('automated'):
        return {},{'state':'duplicate','id':existing['id'],'title':existing['title']}
    if existing:record['id']=existing['id']
    ident=record['id']
    if not re.fullmatch(r'AUTO-[a-f0-9]{18}',ident):raise ValueError('Invalid automatic identity')
    known={r['id'] for r in guide['resources']}
    if len(known)!=len(guide['resources']):raise ValueError('Duplicate guide identity')
    if existing:
        guide['resources']=[record if r['id']==ident else r for r in guide['resources']]
        locations=[(start,end) for identity,start,end in _CardLocations(index).locations if identity==ident]
        if len(locations)!=1:raise ValueError('Automatic source card missing or duplicated')
        start,end=locations[0];index=index[:start]+index[end:]
    else:
        if ident in known:raise ValueError('Identity collision')
        guide['resources'].append(record)
    marker='<!-- INSERT_'+record['section'].upper()+'_HERE -->'
    if index.count(marker)!=1 or '<template id="resource-source">' not in index:raise ValueError('Bot source marker missing')
    urls=' '.join('<a href="'+html.escape(url,quote=True)+'" target="_blank" rel="noopener noreferrer">Источник</a>' for url in record['urls'])
    card='<div class="glass-card" data-bmc-id="'+ident+'"><h3>'+html.escape(record['title'])+'</h3><p>'+html.escape(record['summary'])+'</p>'+urls+'</div>\n'
    index=index.replace(marker,card+marker)
    # Only automatic assignments are replaced. Curated BMC recommendations remain unchanged.
    for task in routes['tasks']:
        for step in task['steps']:step['resources']=[i for i in step['resources'] if i!=ident]
    by_task={t['id']:t for t in routes['tasks']}
    if not record['archive_reason'] and record['review_state']=='checked':
        for match in decision['routes']:
            task=by_task.get(match['task']);step=match['step']
            if not task or type(step) is not int or not 1<=step<=len(task['steps']):raise ValueError('Invalid route assignment')
            task['steps'][step-1]['resources'].append(ident)
    guide['updated_at']=datetime.now(timezone.utc).isoformat()
    collection=collection_from(guide,routes)
    outputs={'index.html':index,'resource-guide.json':dumps(guide),'task-routes.json':dumps(routes),'collection.json':dumps(collection)}
    for value in outputs.values():
        if re.search(r'[A-Za-z]:[\\/](?:Users|Programming)',value):raise ValueError('Local path in public data')
    return outputs,{'state':decision['state'],'id':ident,'title':record['title'],'routes':decision['routes']}

def publish_decision(repo,branch,decision,snapshot_dir=None,max_attempts=3):
    from github import InputGitTreeElement
    for attempt in range(max_attempts):
        ref=repo.get_git_ref('heads/'+branch);head=repo.get_git_commit(ref.object.sha)
        files={path:repo.get_contents(path,ref=head.sha).decoded_content.decode('utf8') for path in PATHS[:3]}
        outputs,result=apply_decision(files,decision)
        if not outputs:return result
        entries=[InputGitTreeElement(path=path,mode='100644',type='blob',sha=repo.create_git_blob(text,'utf-8').sha) for path,text in outputs.items()]
        tree=repo.create_git_tree(entries,base_tree=head.tree)
        commit=repo.create_git_commit('Review link and update task collection',tree,[head])
        try:ref.edit(commit.sha,force=False)
        except Exception as error:
            if getattr(error,'status',None) in {409,422} and attempt+1<max_attempts:continue
            raise
        result['commit']=commit.sha;result['previous_commit']=head.sha
        if snapshot_dir:
            target=Path(snapshot_dir)/commit.sha;target.mkdir(parents=True,exist_ok=True)
            for path,text in outputs.items():(target/path).write_bytes(text.encode('utf8'))
            (target/'receipt.json').write_text(dumps(result),encoding='utf8')
        return result
    raise RuntimeError('Concurrent update did not settle')
