"""Evidence-bound routing. An unread page cannot become a recommendation."""
from datetime import datetime,timezone
from urllib.parse import urlsplit
import hashlib,math,re
from curation_queue import canonical_url,public_candidate

# Distinctive purpose cues; generic words such as AI, app and software do not count.
CUES={
 'website':['website builder','web development','frontend','web design','landing page','react','tailwind','дизайн сайта','создание сайтов','веб-интерфейс'],
 'code':['code review','coding assistant','debugging','unit test','developer tools','code editor','code formatter','linter','linting','refactor','programming','отладка','программирование','тестирование кода'],
 'research':['research papers','scientific research','literature review','citations','academic search','fact checking','научные статьи','научных статей','исследований','первоисточники'],
 'study':['course','curriculum','tutorial','learning platform','education','practice exercises','learn programming','учебный','учебные','обучение','самообучение','курс'],
 'documents':['pdf extraction','ocr','presentation','slides','document editor','pdf converter','презентаций','презентации','документов','распознавание текста'],
 'media':['text to speech','text-to-speech','speech to text','speech-to-text','transcription','voice input','voice cloning','speech synthesis','image generation','video editor','upscaling','image restoration','audio generation','генерации изображений','озвучка','видеоредактор'],
 'productivity':['task management','weekly planner','calendar','note taking','productivity','kanban','планирование','список задач','календарь','управление задачами'],
 'computer':['file transfer','send files','cross-platform sharing','screen mirroring','remote desktop','windows widgets','network diagnostic','передача файлов','передачи файлов','локальной сети','виджеты windows','связи устройств']}

def norm(value):return re.sub(r'\s+',' ',str(value or '').casefold().replace('ё','е')).strip()
def clean(value,limit):return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',str(value or '')).strip()[:limit]
def purpose_scores(review):
    fields=[(norm(review.get('title')),4),(norm(review.get('description')),3),(norm(review.get('text','')[:9000]),1)]
    result=[]
    for task,cues in CUES.items():
        hits=[];score=0
        for cue in cues:
            best=max((weight for text,weight in fields if cue in text),default=0)
            if best:score+=best;hits.append(cue)
        if score:result.append((score,task,hits))
    return sorted(result,reverse=True)

def step_for(task,text):
    text=norm(text)
    checks={
     'website':[(1,['brief','planning']),(2,['design','layout','component'])],
     'code':[(3,['test','debug','bug','отлад','linter','lint','formatter']),(1,['documentation','codebase','explore'])],
     'research':[(3,['compare','review','evidence','fact']),(4,['report','writing'])],
     'study':[(3,['practice','exercise','mentor','упражнен','практик'])],
     'documents':[(2,['pdf','ocr','extract']),(3,['slides','presentation','редактор'])],
     'media':[(2,['upscal','restoration','resolution']),(4,['video editor','монтаж'])],
     'productivity':[(4,['calendar','weekly','недел']),(1,['brain dump'])],
     'computer':[(2,['file','sharing','transfer','mirroring','файл','экран']),(1,['requirements','gpu'])]}
    for step,cues in checks.get(task,[]):
        if any(cue in text for cue in cues):return step
    return {'website':3,'code':2,'research':2,'study':2,'documents':3,'media':3,'productivity':2,'computer':3}[task]

def decide(review,model=None):
    if review['status']=='rejected' or not public_candidate(review['requested_url']):return {'state':'rejected','record':None,'routes':[]}
    url=review.get('final_url') or review['requested_url']
    if not public_candidate(url):return {'state':'rejected','record':None,'routes':[]}
    if review['status']=='gone' or review.get('repo_archived'):
        return {'state':'discarded','record':None,'routes':[],'reason':'deleted_page' if review['status']=='gone' else 'archived_repository'}
    if review['status']!='readable':
        return {'state':'needs_review','record':None,'routes':[],'reason':review.get('reason'),'retryable':review['status'] in {'transient_error','access_limited'}}
    hosts={urlsplit(review['requested_url']).hostname,urlsplit(url).hostname}
    if hosts & {'github.com','www.github.com','api.github.com','raw.githubusercontent.com'}:
        if review.get('repo_archived') is not False:
            return {'state':'needs_review','record':None,'routes':[],'reason':'repository_status_unverified','retryable':True}
        notice=norm(' '.join([review.get('title',''),review.get('description',''),review.get('text','')[:4000]]))
        if re.search(r'this (?:repository|project) (?:is|has been) archived|development and support have ended|project is no longer maintained',notice):
            return {'state':'needs_review','record':None,'routes':[],'reason':'maintenance_notice_requires_review','retryable':False}
    now=datetime.now(timezone.utc).isoformat();ident='AUTO-'+hashlib.sha256(canonical_url(review['requested_url']).encode()).hexdigest()[:18]
    title=clean(review.get('title'),130) or urlsplit(url).hostname
    if title.startswith('GitHub - '):title=title.removeprefix('GitHub - ').split(':',1)[0].removesuffix(' · GitHub').strip()
    description=clean(review.get('description'),450)
    source_description=description
    status=review['status'];archived=status=='gone' or bool(review.get('repo_archived'));matches=[]
    state='archived' if archived else 'checked' if status=='readable' else 'needs_review'
    reason=''
    if status=='gone':reason='При автоматической проверке страница вернула '+str(review.get('http_status'))+'. Исходная ссылка сохранена.'
    elif review.get('repo_archived'):reason='Репозиторий отмечен владельцем как архивный. Сохранён для справки.'
    scores=purpose_scores(review) if state=='checked' else []
    selected=None
    if scores and scores[0][0]>=7 and len(scores[0][2])>=2 and (len(scores)==1 or scores[0][0]>=scores[1][0]+2):selected=scores[0][1]
    source_text=norm(' '.join([review.get('title',''),review.get('description',''),review.get('text','')]))
    if state=='checked' and isinstance(model,dict):
        confidence=model.get('confidence',0)
        evidence=clean(model.get('evidence'),500)
        candidate=model.get('task')
        if isinstance(candidate,str) and candidate in CUES and type(confidence) in {float,int} and 0.88<=confidence<=1 and math.isfinite(confidence) and isinstance(model.get('evidence'),str) and len(norm(evidence))>=35 and norm(evidence) in source_text:
            if any(task==candidate and score>=3 for score,task,_ in scores):
                selected=candidate
                if isinstance(model.get('title'),str):title=clean(model['title'],130) or title
                if isinstance(model.get('summary'),str):description=clean(model['summary'],450) or description
    if selected:
        step=step_for(selected,' '.join([title,description,review.get('text','')[:3000]]))
        names={'website':'создание сайта','code':'работа с кодом','research':'поиск и проверка источников','study':'обучение','documents':'подготовка документов','media':'работа с медиа','productivity':'организация дел','computer':'компьютер и связь устройств'}
        if not re.search('[а-яё]',description,re.I):
            description='Публичный ресурс для задачи «'+names[selected]+'». Используй на указанном шаге; поддерживаемые функции и условия проверь по первоисточнику.'
            if selected=='code' and any(cue in source_text for cue in ['linter','code formatter','linting']):
                description='Линтер и форматировщик кода для поиска типичных ошибок и единого стиля. Перед запуском сверь поддерживаемый язык и правила своего проекта.'
        why=description
        matches=[{'task':selected,'step':step,'why':why}]
    elif state=='checked':return {'state':'needs_review','record':None,'routes':[],'reason':'uncertain_purpose','retryable':False}
    section={'website':'dev','code':'prog','research':'study','study':'study','documents':'study','media':'ai','productivity':'ideas','computer':'sys'}.get(selected,'ideas')
    if not description:description='Сохранённая ссылка на '+(urlsplit(url).hostname or 'публичный ресурс')+'. '+('Содержание пока не удалось проверить.' if state=='needs_review' else 'Назначение следует сверить по первоисточнику.')
    caveats=['Автоматически прочитан доступный текст страницы. Работа программы и заявленные результаты не испытывались.']
    if state=='needs_review':caveats.insert(0,'Нужна перепроверка: '+clean(review.get('reason') or 'назначение не удалось уверенно определить',180)+'. В маршруты пока не добавлено.')
    record={'id':ident,'title':title,'section':section,'status':'page_read' if state=='checked' else 'page_only',
      'summary':description,'details':source_description or description,'caveats':caveats,'urls':list(dict.fromkeys([review['requested_url'],url])),
      'archive_reason':reason,'reviewed_on':now[:10],'reading_scope':'Автоматический разбор доступного публичного текста; не полное изучение репозитория или курса.',
      'automated':True,'review_state':state,'route_matches':matches,
      'source_check':{k:review.get(k) for k in ['http_status','checked_at','content_sha256','content_truncated']},
      'source_text_characters':len(review.get('text',''))}
    return {'state':state,'record':record,'routes':matches,'retryable':status in {'transient_error','access_limited'}}
