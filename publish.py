"""Publish the approved, already public snapshot. No spreadsheet or Drive access."""
import base64, hashlib, html, json, os, re, subprocess, sys
from pathlib import Path
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

BASE = os.environ['SITE']
ROOT = urlparse(BASE).path.rstrip('/')
out = Path('dist')
assets = out / 'assets'
assets.mkdir(parents=True, exist_ok=True)
snapshot = json.loads(Path(sys.argv[1]).read_text())
source = snapshot['html']
sha = snapshot['sha']
if hashlib.sha256(source.encode()).hexdigest() != sha:
    raise ValueError('Unexpected public snapshot checksum')
payload = source.split('window.labReview=true;const pages=', 1)[1]
decoder = json.JSONDecoder()
pages, end = decoder.raw_decode(payload)
images, _ = decoder.raw_decode(payload[end:].split(',images=', 1)[1])
style = source.split('<style>', 1)[1].split('</style>', 1)[0]
client = source.split('window.scrollTo({top:0,behavior:"instant"});',1)[1].split('\n if(target&&target!==',1)[0]
if not client.startswith('(()=>') or 'mail' not in client:
    raise ValueError('Unexpected client format')
if '<!-- ' in source:
    (assets / 'font-license.txt').write_text(source.rsplit('<!-- ',1)[1].split('-->',1)[0])

def persist(data):
    meta, encoded = data.split(';base64,',1)
    raw = base64.b64decode(encoded, validate=True)
    ext = meta.split('/')[-1].lower()
    if ext not in ('png','jpeg','jpg','webp','gif','woff2','avif'):
        raise ValueError('Unexpected media type: '+ext)
    name = hashlib.sha256(raw).hexdigest()[:24]+'.'+ext
    (assets / name).write_bytes(raw)
    return ROOT+'/assets/'+name

style = re.sub(r'data:(?:font|image)/[a-zA-Z0-9]+;base64,[a-zA-Z0-9/=+]+',lambda m:persist(m[0]),style)
files = {path:persist(content) for path,content in images.items()}
def clean(text):
    for old, new in [
        ('검토용 시안  ·  AI 콘셉트 이미지','AI 콘셉트 이미지'),
        ('Review draft  ·  AI concept image','AI concept image'),
        (' · 검토용 시안',''),(' · Review draft',''),
        ('검토용 시안',''),('Review draft',''),('대표 후보','주요 논문'),
        ('연구실 시안','환경생물공학 연구실'),
        ('확인 필요는 모집 중이라는 뜻인가요?','현재 지원할 수 있나요?'),
        ('Does “To be confirmed” mean there is a vacancy?', 'Are there current openings?'),
        ('확인 필요','모집 여부 문의'),('To be confirmed','Enquire about openings')
    ]:
        text = text.replace(old,new)
    return text

docs = {}
for route,(title,markup) in pages.items():
    if not re.fullmatch(r'/(ko|en)/(?:[A-Za-z0-9_-]+/)*',route):
        raise ValueError('Invalid route')
    doc = BeautifulSoup(markup,'html.parser')
    for a in doc.select('a[href]'):
        dest = a['href']
        if dest.startswith('#/'):
            a['href'] = ROOT+dest[1:]
    for img in doc.select('[data-img]'):
        img['src'] = files[img.attrs.pop('data-img')]
        img['decoding'] = 'async'
    for el in doc.select('.controls small,.crumb small,.copy span,.counts,.band p,section.project b,details summary'):
        for leaf in list(el.find_all(string=True)):
            leaf.replace_with(clean(str(leaf)))
    for el in doc.select('.crumb small,.controls small'):
        if not el.get_text(strip=True): el.decompose()
    docs[route] = doc

for lang in ['ko','en']:
    ko = lang=='ko'
    def tr(a,b): return a if ko else b
    prefix = '/'+lang+'/'
    def get(path): return docs[prefix+path+('/' if path else '')]
    home, about, people, lab, research, papers, news = map(get,['','about','people','facilities','research','publications','news'])
    def htmlpart(raw): return BeautifulSoup(raw,'html.parser')
    metrics = [
        ('research/', len(research.select('a.areaRow')),tr('연구 분야','Research areas')),
        ('publications/',len(papers.select('[data-entry]')),tr('수록 논문','Listed publications')),
        ('research/#projects',len(research.select('#projects .project')),tr('연구 과제','Projects')),
        ('people/',len(people.select('section.subsection:not(#alumni) .project')),tr('연구원','Researchers'))
    ]
    items = ''.join(f'<a href="{ROOT+prefix+path}"><strong>{n}</strong><span>{label}</span></a>' for path,n,label in metrics if n)
    for old in home.select('.counts'): old.decompose()
    home.select_one('.hero').insert_after(htmlpart('<section class="lab-stats"><div class="wrap">'+items+'</div></section>'))
    for element in people.select('p.notice') + lab.select('p.notice'): element.decompose()
    for view,proj_page in docs.items():
        if view.startswith(prefix+'research/'):
            for flag in proj_page.select('#projects .project b'):
                if flag.get_text(strip=True) in ('확인 필요','To be confirmed','Unconfirmed','TBC'):
                    flag.string=tr('연구 과제','Research project')
    if not lab.select('.inside > .project'):
        for page,dom in docs.items():
            if not page.startswith(prefix): continue
            for link in dom.find_all('a',href=ROOT+prefix+'facilities/'):
                link.string = tr('연구 방법','Methods')
        for h in lab.select('.pageHero h1,.crumb span'): h.string = tr('연구 방법','Methods')
    # Use only dated news entered by the manager. Do not invent founding dates.
    entries = news.select('a.newsRow[href*="/news/"]')
    history = about.select('#timeline ~ section.subsection')
    for section in history:
        if 'Founding dates' in section.text or '설립 연도' in section.text:
            section.decompose()
    if entries:
        timeline = about.new_tag("section",id="history",attrs={"class":"subsection"})
        head = about.new_tag("h2")
        head.string = tr("연구실 연혁","Lab timeline")
        timeline.append(head)
        for entry in sorted(entries,key=lambda r:r.time.text,reverse=True):
            timeline.append(htmlpart(str(entry)))
        about.select_one('.inside').append(timeline)
    else:
        for s in home.select('section.ruled'):
            if s.select_one('.newsList'): s.decompose()
        for p in news.select('p.note'):
            p.string=tr('연구실의 최근 논문을 발행 연도순으로 소개합니다.','Recent publications in chronological order.')
    # Give the about page a dated project record even before news is added.
    records = []
    for p in research.select('#projects .project[id]'):
        period = p.select_one('small')
        if period and period.text.strip() and p.h3:
            records.append((period.text.strip(),p.h3.text,p['id']))
    if records:
        block = about.new_tag('section',attrs={'class':'subsection','id':'project-timeline'})
        heading = about.new_tag('h2')
        heading.string = tr('연구과제 연혁','Project timeline')
        block.append(heading)
        for period,project,ident in sorted(records, reverse=True):
            row=about.new_tag('div',attrs={'class':'project'})
            date=about.new_tag('b')
            date.string=period
            a=about.new_tag('a',href=ROOT+prefix+'research/#'+ident)
            a.string=project+' →'
            row.extend([date,a])
            block.append(row)
        about.select_one('.inside').append(block)
    for el in get('join').select('section.project a[href^="mailto:"]'):
        el.string=tr('지원 문의 작성 ↗','Prepare an enquiry ↗')
    if not people.select('.subsection .project'):
        for a in people.select('.inside > a.btn'):
            a['class'].append('join-space')
    print(lang, 'Published counts', [m[1] for m in metrics], 'Gallery',len(news.select('.photo')))


# Reuse the site's tested navigation, slideshow, filters, and accessible dialogs.
def patch(start,end,new):
    global client
    a = client.index(start)
    b = client.index(end,a)
    client=client[:a]+new+client[b:]

patch('const body=programme?', "link.setAttribute('aria-haspopup'",r"""
 const body=programme?(ko?
  '조철웅 교수님 안녕하세요.\n'+programme+' 참여 가능 여부를 문의드립니다.\n\n이름 및 소속 · 학년: \n관심 연구 분야: \n지원 동기: \n참여 희망 시기: \n'+
  (/석사|박사/.test(programme)?'학위 과정 및 연구 경험: \n':'')+
  '\n지원 절차와 필요한 서류를 안내해 주시면 감사하겠습니다.\n감사합니다.':
  'Dear Professor Cho,\nI would like to enquire about '+programme+'.\n\nName and affiliation: \nResearch interests: \nMotivation: \nPreferred starting date: \n'+
  (/master|ph\.?d|doctoral/i.test(programme)?'Degree and research experience: \n':'')+
  '\nCould you please advise on availability, application steps and required documents?\nThank you.'):''
 """)
patch('const mail=', 'panel.append(hint)', r"""
 const actions=add('div','','compose-options')
 function action(title,href){
   const a=document.createElement('a');a.href=href;a.textContent=title
   a.target='_blank';a.rel='noopener noreferrer';actions.append(a);return a
 }
 const gmail=new URL('https://mail.google.com/mail/')
 gmail.search=new URLSearchParams({view:'cm',fs:'1',to:recipient,su:subject,body}).toString()
 action(ko?'Gmail로 작성 ↗':'Gmail ↗',gmail.href)
 const naver=action(ko?'네이버 메일 열기 ↗':'Naver Mail ↗','https://mail.naver.com/')
 naver.addEventListener('click',()=>hint.textContent=ko?'네이버 메일에서 받는 사람과 제목, 본문을 붙여넣어 주세요.':'Paste the address, subject and message into Naver Mail.')
 const app=action(ko?'기본 메일 앱 열기':'Default email app','mailto:'+recipient+'?subject='+encodeURIComponent(subject)+'&body='+encodeURIComponent(body.replaceAll('\n','\r\n')))
 app.removeAttribute('target')
 app.onclick=()=>{hint.textContent=ko?'앱이 열리지 않으면 Gmail을 선택하거나 양식을 복사하세요.':'If no app opens, use Gmail or copy the template.'}
 const combined=(ko?'받는 사람: ':'To: ')+recipient+'\n'+(ko?'제목: ':'Subject: ')+subject+'\n\n'+body
 const copyAll=add('button',ko?'주소·제목·본문 모두 복사':'Copy complete template','btn full-template')
 const fallback=add('textarea','','mail-field')
 fallback.readOnly=true;fallback.hidden=true;fallback.value=combined;fallback.rows=5
 fallback.setAttribute('aria-label',ko?'전체 양식':'Complete template')
 copyAll.onclick=async()=>{fallback.hidden=false;await copy(combined,fallback);if(document.activeElement!==fallback)fallback.hidden=true}
 add('p',ko?'네이버 메일은 양식을 복사해 붙여넣으세요. 메일에서 내용을 작성하고 직접 전송해야 문의가 접수됩니다.':'For Naver Mail, copy the template. Edit and send from your own mailbox. No message is sent automatically.')
 """)
patch('if(dlg){let ix=0',"all('img').forEach",r"""
if(dlg && photos.length){
 let ix=0, selection=photos, count=12
 const grid=photos[0].parentElement
 const year=p=>(p.textContent.match(/\b(?:19|20)\d{2}(?=-|\.\s?\d|\/|$)/g)||[]).pop()||''
 const years=[...new Set(photos.map(year).filter(Boolean))].sort().reverse()
 const select=document.createElement('select')
 select.setAttribute('aria-label',ko?'사진 연도':'Photo year')
 select.className='album-year'
 select.add(new Option(ko?'전체 연도':'All years',''))
 years.forEach(y=>select.add(new Option(y,y)))
 if(years.length)grid.before(select)
 const more=document.createElement('button')
 more.className='link';more.type='button';grid.after(more)
 function refresh(){
  selection=photos.filter(p=>!select.value||year(p)===select.value)
  photos.forEach(p=>p.hidden=true)
  selection.slice(0,count).forEach(p=>p.hidden=false)
  more.hidden=count>=selection.length
  more.textContent=(ko?'사진 더 보기':'Show more photos')+' ('+Math.min(count,selection.length)+' / '+selection.length+')'
 }
 select.onchange=()=>{count=12;refresh()}
 more.onclick=()=>{let first=selection[count];count+=12;refresh();first?.focus({preventScroll:true})}
 refresh()
 function view(i){
  ix=(i+selection.length)%selection.length
  const p=selection[ix],img=p.querySelector('img')
  const image=dlg.querySelector('img')
  image.src=img.src;image.alt=img.alt
  dlg.querySelector('span').textContent=p.textContent+' · '+(ix+1)+' / '+selection.length
  if(!dlg.open)dlg.showModal()
 }
 photos.forEach(p=>p.onclick=()=>view(selection.indexOf(p)))
 dlg.querySelector('.close').onclick=()=>dlg.close()
 all('[data-shift]').forEach(b=>b.onclick=()=>view(ix+Number(b.dataset.shift)))
 dlg.onkeydown=e=>{if(e.key==='ArrowLeft')view(ix-1);if(e.key==='ArrowRight')view(ix+1)}
 let startX=0
 dlg.ontouchstart=e=>{startX=e.changedTouches[0].clientX}
 dlg.ontouchend=e=>{let dx=e.changedTouches[0].clientX-startX;if(Math.abs(dx)>64)view(ix-Math.sign(dx))}
}
""")
style += """
.lab-stats{background:#f2f7f5;border-bottom:1px solid #dae8e4}
.lab-stats .wrap{display:flex;padding:27px 0;justify-content:center}
.lab-stats a{display:flex;justify-content:center;align-items:center;gap:16px;flex:1;color:#24473f;font-weight:570}
.lab-stats a+a{border-left:1px solid #c8dcd5}
.lab-stats strong{font:600 34px/1.1 Georgia,serif;color:#166454;font-variant-numeric:lining-nums}
.lab-stats a:hover span{text-decoration:underline;text-underline-offset:5px}
#history a{display:grid;grid-template-columns:120px 110px 1fr auto;gap:12px}
.album-year{padding:10px 18px;margin:0 0 22px;background:white;color:var(--ink);border:1px solid var(--line)}
.join-space{margin-top:28px}
#alumni .project,#professor,.inside>.project{overflow-wrap:anywhere}
#professor img,.inside>.project img{max-width:100%;height:auto}
.compose-options{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 12px}
.compose-options a{display:flex;align-items:center;justify-content:center;padding:8px 12px;min-height:44px;font-weight:600;font-size:14px;border:1px solid #9cb8b2;border-radius:4px;color:#055a4c}
.compose-options a:hover{background:#eff6f4}
.enquiry .full-template{margin:0;width:100%;justify-content:center}
.enquiry [hidden],.photo[hidden],#gallery button[hidden]{display:none!important}
.enquiry{max-height:91vh;max-height:91dvh;overflow:auto}
.enquiry .mail-field{box-sizing:border-box;max-width:100%}
.enquiry [role=status]{position:sticky;bottom:0;background:#fff}
@media(prefers-reduced-motion:no-preference){
 .btn,.compose-options a,.lab-stats a{transition:background-color .18s,color .18s,transform .18s}
 .btn:hover{transform:translateY(-2px)}
 .enquiry[open]{animation:appear .22s both}
}
@media(max-width:1130px){
 nav.open{overflow-y:auto;max-height:calc(100dvh - var(--top));overscroll-behavior:contain}
}
@media(max-width:720px){
 .bar,.brand,.labTitle,main,.inside,.project>*,.profile>*,.heroInner,.paper>*,.actions,.newsRow>*{min-width:0}
 .bar{gap:4px}.brand{flex:1;gap:6px}.labTitle{padding-inline-start:7px}
 .schoolLogo{width:clamp(73px,23vw,112px);height:auto}
 .brand strong,html:lang(en) .brand strong{white-space:normal;overflow-wrap:normal;word-break:keep-all}
 .utilities{flex-shrink:0;gap:4px}.language{gap:4px}
 .hamburger{width:42px}
 .heroInner p,.hero h1,.hero h2,.paper h3,.profile h3,.inside h1,.pageHero h1,.project h3,.newsRow,.feature h2{overflow-wrap:anywhere;white-space:normal}
 .hero .actions{flex-wrap:wrap;gap:8px}
 .hero .actions .btn{min-width:0;max-width:100%;padding-inline:12px;gap:6px}
 .lab-stats .wrap{padding:19px 0}
 .lab-stats a{flex-direction:column;gap:6px;text-align:center;font-size:13px}
 .lab-stats strong{font-size:26px}
 .compose-options a{flex:1 0 44%;font-size:14px}
 #history a{display:flex;flex-wrap:wrap}
 #history a span{flex:1 0 100%}
 .photo img{max-width:100%}
 .inside a,footer a,.newsList span,.inside p,.hero .eyebrow{overflow-wrap:anywhere}
 .hero .controls small{max-width:39%;text-align:right}
}
@media(max-width:374px){
 .brand .schoolLogo{width:69px}.brand strong,html:lang(en) .brand strong{font-size:12px}
 .language a{padding:5px 2px}.hero .actions .btn{font-size:13px;padding:9px}
 .hero .actions{gap:5px}.lab-stats a{font-size:11.5px}
 .compose-options a{flex-basis:100%}
}
"""


def static(name,value):
    filename=name.split('.')[0]+'-'+hashlib.sha256(value.encode()).hexdigest()[:14]+'.'+name.split('.')[1]
    (assets/filename).write_text(value)
    return ROOT+'/assets/'+filename
js=static('main.js',client)
css=static('site.css',style)
subprocess.run(['node','--check',str(assets/Path(js).name)],check=True)
sitemap=[]
for route,doc in docs.items():
    lang=route.split('/')[1]
    locale='ko_KR' if lang=='ko' else 'en_US'
    alt='en' if lang=='ko' else 'ko'
    other='/'+alt+route[3:]
    url=BASE+route[1:]
    title=clean(pages[route][0])
    if route.endswith('/facilities/') and doc.h1: title=doc.h1.text+' | '+doc.select_one('.brand strong').text
    home=docs['/'+lang+'/']
    description=home.select_one('.hero p').get_text(' ',strip=True)
    cover=urljoin(BASE,home.select_one('img.cover')['src'])
    head=BeautifulSoup('<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title></title></head>','html.parser')
    head.title.string=title
    for key,value in {'description':description,'og:type':'website','og:locale':locale,'og:title':title,'og:description':description,'og:url':url,'og:image':cover,'twitter:card':'summary_large_image','twitter:title':title,'twitter:image':cover}.items():
        tag=head.new_tag('meta',content=value)
        tag['property' if key.startswith('og:') else 'name']=key
        head.head.append(tag)
    for rel,href,hreflang in [('canonical',url,''),('alternate',url,lang),('alternate',BASE+other[1:],alt),('stylesheet',css,'')]:
        tag=head.new_tag('link',rel=rel,href=href)
        if hreflang: tag['hreflang']=hreflang
        head.head.append(tag)
    head.head.append(head.new_tag('script',src=js,defer=''))
    for a in doc.select('a[href]'):
        v=a['href']
        if v.startswith(ROOT+'/'):
            path=urlparse(v).path[len(ROOT):]
            if path not in docs: raise ValueError('Missing internal route '+path)
    output=f'<!doctype html><html lang="{lang}">{head}<body>{doc}</body></html>'
    if '검토용 시안' in output or 'Review draft' in output:
        raise ValueError('Review label remains on '+route)
    fn=out/route.strip('/')/'index.html'
    fn.parent.mkdir(parents=True,exist_ok=True)
    fn.write_text(output)
    if route=='/ko/': (out/'index.html').write_text(output)
    sitemap.append('<url><loc>'+html.escape(url)+'</loc></url>')
(out/'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join(sitemap)+'</urlset>')
(out/'robots.txt').write_text('User-agent: *\nAllow: /\nSitemap: '+BASE+'sitemap.xml\n')
(out/'404.html').write_text('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>환경생물공학 연구실</title><main style="font:18px/1.6 sans-serif;max-width:44rem;margin:15vh auto;padding:1rem"><h1>페이지를 찾을 수 없습니다.</h1><a href="'+ROOT+'/ko/">연구실 홈으로 돌아가기</a> · <a href="'+ROOT+'/en/">English</a></main></html>')
(out/'revision.txt').write_text(sha+'-'+os.environ['GITHUB_SHA'])
print('Exported',len(docs),'routes,',len(files),'media assets')
