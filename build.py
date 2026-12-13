"""Build a private offline workbench from a read-only Zotero transaction."""
from pathlib import Path
import sqlite3,datetime,json,html,os,re,tempfile,sys,webbrowser
from html.parser import HTMLParser
from collections import defaultdict
base=Path(__file__).resolve().parent
private=Path.home()/'.shiye-data'
root=None
page=None
class Plain(HTMLParser):
 def __init__(self):
  super().__init__();self.buf=[]
 def handle_data(self,x):self.buf.append(x)
 def handle_endtag(self,t):
  if t in ['p','div','br','li','h1','h2','blockquote']:self.buf.append('\n')
def plain(x):
 p=Plain();p.feed(x or '');return ''.join(p.buf).strip()
def collect():
 db=sqlite3.connect((root/'zotero.sqlite').as_uri()+'?mode=ro',uri=True,timeout=4)
 db.execute('PRAGMA query_only=ON')
 db.execute('BEGIN')
 try:
  def rows(q):return db.execute(q)
  alive={i:(k,t,d) for i,k,t,d in rows("select itemID,key,typeName,dateModified from items join itemTypes using(itemTypeID) join libraries using(libraryID) where libraries.type='user' and itemID not in (select itemID from deletedItems)")}
  attrs=defaultdict(dict)
  for i,f,v in rows("select itemID,fieldName,value from itemData join fields using(fieldID) join itemDataValues using(valueID) where fieldName in ('title','date','publicationTitle','publisher','DOI','bookTitle')"):attrs[i][f]=v
  authors=defaultdict(list);tags=defaultdict(set);cats=defaultdict(set)
  for i,l,f in rows('select itemID,lastName,firstName from itemCreators join creators using(creatorID) order by orderIndex'):
   authors[i].append((l or '')+(' ' if re.search('[a-zA-Z]',l or '') and f else '')+(f or ''))
  for i,t in rows('select itemID,name from itemTags join tags using(tagID)'):tags[i].add(t)
  groups={i:(n,p) for i,n,p in rows('select collectionID,collectionName,parentCollectionID from collections')}
  for i,c in rows('select itemID,collectionID from collectionItems'):
   while c in groups and c not in cats[i]:
    cats[i].add(c);c=groups[c][1]
  docs={};owner={};at={};records=[]
  def add(i,standalone=False):
   k,t,d=alive[i];v=attrs[i];owner[i]=i
   docs[i]=dict(key=k,title=plain(v.get('title')) or '未命名条目',kind='独立附件' if standalone else t,author='、'.join(authors[i]),year=v.get('date',''),source=v.get('publicationTitle') or v.get('bookTitle') or v.get('publisher',''),doi=v.get('DOI',''),mod=d,cats=list(cats[i]),tags=sorted(tags[i]),files=[])
  for i,(_,t,_) in alive.items():
   if t not in ('attachment','annotation','note'):add(i)
  for i,p,path,mime in rows('select itemID,parentItemID,path,contentType from itemAttachments'):
   if i not in alive or (p and p not in docs):continue
   if not p:add(i,True)
   o=p or i;owner[i]=o;k=alive[i][0];link=''
   if path and path.startswith('storage:'):
    folder=(root/'storage'/k).resolve();fp=(folder/path[8:]).resolve()
    if folder.parent==(root/'storage').resolve() and fp.is_relative_to(folder) and fp.is_file() and fp.suffix.lower() in ('.pdf','.epub','.png','.jpg','.jpeg','.docx'):link=fp.as_uri()
   a=dict(key=k,name=attrs[i].get('title') or (path or '附件').split(':')[-1],pdf=mime=='application/pdf',url=link)
   at[i]=a;doc=docs[o];doc['files'].append(a);doc['cats']=sorted(set(doc['cats'])|cats[i]);doc['tags']=sorted(set(doc['tags'])|tags[i])
  for i,p,t,txt,c,pg,pos,sort in rows('select itemID,parentItemID,type,text,comment,pageLabel,position,sortIndex from itemAnnotations order by sortIndex'):
   if i not in alive or p not in at:continue
   try:idx=json.loads(pos or '{}').get('pageIndex')
   except (ValueError,AttributeError):idx=None
   k,_,dt=alive[i];o=owner[p];owner[i]=o
   records.append(dict(k=k,d=docs[o]['key'],a=at[p]['key'],pg=pg or '',n=idx+1 if type(idx)==int and idx>=0 else None,t=txt or '',c=c or '',m=dt,typ=str(t),tags=sorted(tags[i])))
  for i,p,body in rows('select itemID,parentItemID,note from itemNotes'):
   if i not in alive or (p and p not in owner):continue
   txt=plain(body);k,_,dt=alive[i]
   if not p:
    add(i);docs[i]['title']=txt[:50] or '独立笔记'
   records.append(dict(k=k,d=docs[owner[p or i]]['key'],a='',pg='',n=None,t=txt,c='',m=dt,typ='note',tags=sorted(tags[i])))
  return dict(docs=list(docs.values()),rows=records,groups={c:n for c,(n,p) in groups.items()},updated=datetime.datetime.now().strftime('%Y-%m-%d %H:%M'))
 finally:db.close()
def save(data):
 assert len(set(x['k'] for x in data['rows']))==len(data['rows'])
 s=(base/'界面模板.html').read_text(encoding='utf8').replace('<!--DATA-->',json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c'))
 with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=page.parent,delete=False) as f:
  f.write(s)
 os.replace(f.name,page)
 print(data['updated'],len(data['docs']),sum(len(d['files']) for d in data['docs']),len(data['rows']),sum(bool(r['c'].strip()) for r in data['rows']))
# -*- coding:utf-8 -*-
import re,hashlib,argparse
# Generic, editable rules. Score bibliographic metadata first, then distinct passages.
TOPICS={
'技术与社会':'技术哲学|技术理性|技术史|工业化|自动化|媒介|机器|技术变迁|technology|technolog|automation|industry',
'政治与制度':'政治|民主|自由主义|国家治理|制度史|宪政|革命|帝国|君主|主权|politic|democra|statecraft|governance',
'经济与劳动':'经济|资本|市场|贸易|生产力|劳动|财富|边际|货币|财政|关税|econom|labour|labor|capitalis|trade',
'思想与哲学':'哲学|思想史|思想家|观念史|认识论|形而上|概念史|伦理|辩证法|理性主义|philosoph|ethics|intellectual history',
'知识与传播':'知识|出版|报刊|报纸|翻译|译介|传媒|媒体|新闻|阅读史|传播|translat|journalism|publishing|knowledge',
'历史与史学':'史学|历史|档案|近代史|史料|histori|history|archive',
'空间与环境':'环境|生态|气候|地理|城市|乡村|空间|水利|土地|geograph|climate|ecolog|urban|environment',
'社会与文化':'人类学|文化|宗教|民俗|性别|社会学|阶层|身份认同|社会史|社会变迁|culture|gender|anthropolog|religio|sociolog',
'跨国与边疆':'边疆|民族|全球史|外交|跨国|殖民|跨文化|国际关系|global history|colonial|transnational|frontier',
'计算与人工智能':'人工智能|算法|数据科学|神经网络|计算机|机器学习|大模型|computer science|machine learning|artificial intelligence|neural network',
'心理与教育':'心理|认知|教育|教学|学校|psycholog|education|cognitive',
'生命与医学':'医学|临床|生物学|健康|医疗|疾病|medical|clinical|biology|health',
'自然科学':'物理学|数学|化学|天文学|量子|物质科学|physics|chemistry|mathematic|quantum',
'文学与艺术':'美学|文学|小说|绘画|音乐|艺术|戏剧|诗歌|电影|literature|fiction|aesthetic|cinema|poetry',
'法律与规范':'法律|法学|司法|刑法|法理|法庭|立法|jurisprudence|legal|judicial'
}
def enrich(data):
 rows=defaultdict(list)
 for r in data['rows']:rows[r['d']].append(r)
 for d in data['docs']:
  primary=' '.join([d['title'],*d['tags'],d['source']]).lower()
  categories=' '.join(data['groups'].get(c,'') for c in d['cats']).lower()
  extracts=[(' '.join([r['c'],r['t'],*r['tags']])).lower()[:3000] for r in rows[d['key']]]
  choices=[]
  for name,words in TOPICS.items():
   terms=words.split('|')
   a=[w for w in terms if w in primary];b=[w for w in terms if w in categories]
   hits=[next((w for w in terms if w in t),None) for t in extracts]
   hits=[w for w in hits if w]
   if not a and not b and (len(hits)<2 or len(hits)<len(extracts)*.04):continue
   score=10*bool(a)+5*bool(b)+min(4,len(hits)*6/max(1,len(extracts)))
   reason=('书目或标签含「'+a[0]+'」' if a else '分类名含「'+b[0]+'」' if b else str(len(hits))+' 条摘录或评注涉及「'+hits[0]+'」等关键词')
   choices.append((score,name,reason))
  d['suggest']={n:r for _,n,r in sorted(choices,reverse=True)[:3]}
  if not choices and d['cats']:
   name=next((data['groups'].get(c,'') for c in sorted(d['cats'],reverse=True) if len(data['groups'].get(c,''))>2),'')
   if name:d['suggest']={name:'沿用 Zotero 分类'}
 return data
def demo():
 docs=[];records=[]
 for i,(title,tag,txt,c) in enumerate([
  ('钟表与工厂','技术史','工厂的钟声划定了劳动日的起点。','谁能决定一段时间的用途？'),
  ('闲暇的分配','经济','节省下来的工时并不必然成为个人的闲暇。','时间的分配决定效率能否带来自由。'),
  ('地方报刊中的新生活','传播','报纸上出现了按分钟安排日常起居的专栏。','新的时间观念如何走出工厂？')]):
  k='DEMO000'+str(i)
  docs.append(dict(key=k,title=title,kind='book',author='虚构材料',year='',source='',doi='',mod='2026-01-01',cats=[],tags=[tag],files=[]))
  records.append(dict(k='TEST000'+str(i),d=k,a='',pg=str(12+i),n=None,t=txt,c=c,m='2026-01-01',typ='1',tags=[]))
 return dict(docs=docs,rows=records,updated='演示数据 · 均为虚构',groups={})
def select():
 import tkinter as tk
 from tkinter import filedialog
 win=tk.Tk();win.withdraw()
 try:return filedialog.askopenfilename(title='选择个人文献库的 zotero.sqlite（只读）',filetypes=[('Zotero','zotero.sqlite')],initialdir=str(Path.home()/'Zotero'))
 finally:win.destroy()
def launch():
 global root,page
 parser=argparse.ArgumentParser()
 parser.add_argument('database',nargs='?')
 parser.add_argument('--demo',action='store_true')
 parser.add_argument('--select',action='store_true')
 parser.add_argument('--open',action='store_true')
 args=parser.parse_args()
 if not args.demo:private.mkdir(mode=0o700,exist_ok=True)
 cfg=private/'.library-location'
 if args.demo:
  page=base/'演示.html';data=enrich(demo());data['space']='demo'
 else:
  value=args.database or (str(cfg.read_text(encoding='utf8')) if cfg.exists() and not args.select else '')
  if not value and not args.select and (Path.home()/'Zotero/zotero.sqlite').is_file():value=str(Path.home()/'Zotero/zotero.sqlite')
  if not value:
   try:value=select()
   except Exception:value=input('输入 zotero.sqlite 文件路径: ').strip().strip('"')
   if not value:return
  db=Path(value).expanduser().resolve()
  if db.is_dir():db=db/'zotero.sqlite'
  if db.name!='zotero.sqlite' or not db.is_file():raise ValueError('请选择 zotero.sqlite')
  root=db.parent
  data=enrich(collect())
  data['space']=hashlib.sha256(str(db).encode()).hexdigest()[:16]
  page=private/('拾页-'+data['space']+'.html')
 save(data)
 if not args.demo:cfg.write_text(str(db),encoding='utf8')
 print('工作台',page.name,'已归类',sum(bool(d['suggest']) for d in data['docs']))
 if args.open:webbrowser.open(page.as_uri())
if __name__=='__main__':launch()
