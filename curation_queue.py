"""Durable link work; no Telegram text or API credentials are stored in the queue."""
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode,unquote
import hashlib,ipaddress,json,re,sqlite3,time

SENSITIVE_KEYS={'token','access_token','api_key','apikey','key','password','secret','auth','authorization','signature','sig'}

def public_candidate(value):
    value=str(value).strip()
    if value.lower().startswith('www.'):value='https://'+value
    try:
        p=urlsplit(value);host=(p.hostname or '').lower();port=p.port
        if p.scheme not in {'https','http'} or not host or p.username or p.password or port not in {None,80,443}:return None
        if any(ord(c)<33 for c in value) or '\\' in value or host in {'localhost','localhost.localdomain'} or host.endswith(('.local','.internal','.localhost')):return None
        try:
            if not ipaddress.ip_address(host).is_global:return None
        except ValueError:
            if '.' not in host:return None
        pairs=parse_qsl(p.query,keep_blank_values=True)
        if any(k.lower() in SENSITIVE_KEYS for k,_ in pairs):return None
        path=unquote(p.path).lower()
        if host in {'t.me','telegram.me','www.t.me'} and (path.startswith(('/+','/joinchat/','/c/'))):return None
        if host.endswith(('chatgpt.com','claude.ai')) and path.startswith(('/c/','/chat/')):return None
        return urlunsplit((p.scheme,p.netloc,p.path,p.query,''))
    except (ValueError,UnicodeError):return None

def canonical_url(value):
    p=urlsplit(value);host=(p.hostname or '').lower().removeprefix('www.')
    port=p.port
    if port and port not in {80,443}:host+=':'+str(port)
    if ':' in host and not host.startswith('['):host='['+host+']'
    query=[(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in {'fbclid','gclid','erid'}]
    path=p.path.rstrip('/')
    if host=='github.com' and path.endswith('.git'):path=path[:-4]
    return urlunsplit(('https',host,path,urlencode(sorted(query)),''))

def extract_candidates(text,entities=()):
    urls=re.findall(r'(?:https?://|www\.)[^\s<>"\]]+',text or '',re.I)
    for entity in entities or ():
        get=lambda key:entity.get(key) if isinstance(entity,dict) else getattr(entity,key,None)
        if str(get('type'))=='text_link' and get('url'):urls.append(get('url'))
        elif str(get('type'))=='url':
            start=int(get('offset') or 0)*2;end=start+int(get('length') or 0)*2
            urls.append((text or '').encode('utf-16-le')[start:end].decode('utf-16-le',errors='replace'))
    result=[];seen=set();blocked=0
    for value in urls:
        value=value.rstrip('.,;!?')
        while value.endswith(')') and value.count(')')>value.count('('):value=value[:-1]
        safe=public_candidate(value)
        if not safe:blocked+=1;continue
        p=urlsplit(safe)
        if p.hostname in {'t.me','telegram.me'} and len(p.path.strip('/').split('/'))<2:continue
        key=canonical_url(safe)
        if key not in seen:seen.add(key);result.append(safe)
    return result,blocked

class CurationQueue:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS links(
                id INTEGER PRIMARY KEY, canonical TEXT NOT NULL UNIQUE, url TEXT NOT NULL,
                chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0, lease REAL NOT NULL DEFAULT 0,
                result TEXT, error TEXT, created REAL NOT NULL)''')
    @contextmanager
    def connection(self):
        db=sqlite3.connect(self.path,timeout=20);db.row_factory=sqlite3.Row
        try:
            with db:yield db
        finally:db.close()
    def add(self,url,chat_id,message_id):
        if not public_candidate(url):raise ValueError('Private or unsupported URL')
        with self.connection() as db:
            db.execute('INSERT OR IGNORE INTO links(canonical,url,chat_id,message_id,created) VALUES(?,?,?,?,?)',(canonical_url(url),url,chat_id,message_id,time.time()))
            return dict(db.execute('SELECT * FROM links WHERE canonical=?',(canonical_url(url),)).fetchone())
    def claim(self,now=None):
        now=time.time() if now is None else now
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("SELECT * FROM links WHERE (state IN ('pending','retry') AND due<=?) OR (state='running' AND lease<=?) ORDER BY id LIMIT 1",(now,now)).fetchone()
            if not row:return None
            db.execute("UPDATE links SET state='running',attempts=attempts+1,lease=? WHERE id=?",(now+240,row['id']))
            return dict(db.execute('SELECT * FROM links WHERE id=?',(row['id'],)).fetchone())
    def complete(self,ident,state,result=None,error='',delay=0):
        if state not in {'published','duplicate','needs_review','rejected','discarded','retry'}:raise ValueError('Invalid queue state')
        with self.connection() as db:db.execute('UPDATE links SET state=?,result=?,error=?,due=?,lease=0 WHERE id=?',(state,json.dumps(result,ensure_ascii=False) if result else None,error[:100],time.time()+delay,ident))
    def status(self):
        with self.connection() as db:return {row['state']:row['n'] for row in db.execute('SELECT state,count(*) AS n FROM links GROUP BY state')}
    def retry_review(self):
        with self.connection() as db:
            db.execute("UPDATE links SET state='pending',due=0,attempts=0 WHERE state IN ('needs_review','retry')")
            return db.total_changes
