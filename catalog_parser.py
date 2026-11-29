"""Read bot-compatible catalog cards, including legacy and escaped prompt bodies."""
from html.parser import HTMLParser

class CatalogParser(HTMLParser):
    CDATA_CONTENT_ELEMENTS = ('script', 'style', 'xmp')
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.entries=[];self.card=None;self.depth=0;self.title=False;self.desc=False;self.prompt_depth=None;self.raw_prompt=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='div' and 'glass-card' in a.get('class','').split() and self.card is None:
            self.card={'title':'','description':'','prompt':'','url':''};self.depth=0
        if self.card is None:return
        if tag=='div':
            self.depth+=1
            if a.get('id','').endswith('-text'):self.prompt_depth=self.depth
        if tag=='h3':self.title=True
        if tag=='p':self.desc=True
        if tag in {'xmp','pre'}:self.raw_prompt=True
        if tag=='a' and not self.card['url'] and a.get('href','').startswith(('https://','http://')):self.card['url']=a['href']
    def handle_data(self,text):
        if self.card is None:return
        if self.title:self.card['title']+=text
        if self.desc:self.card['description']+=text
        if self.prompt_depth is not None or self.raw_prompt:self.card['prompt']+=text
    def handle_endtag(self,tag):
        if self.card is None:return
        if tag=='h3':self.title=False
        if tag=='p':self.desc=False
        if tag in {'xmp','pre'}:self.raw_prompt=False
        if tag=='div':
            if self.depth==self.prompt_depth:self.prompt_depth=None
            self.depth-=1
            if self.depth==0:
                if self.card['title'].strip():self.entries.append({k:v.strip() for k,v in self.card.items()})
                self.card=None

def parse_catalog(text):
    parser=CatalogParser();parser.feed(text);return parser.entries
