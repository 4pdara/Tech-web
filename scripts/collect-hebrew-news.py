"""Collect public Hebrew headlines. Standard library only; no AI or API key."""
import concurrent.futures
import datetime as dt
import email.utils
import html
import json
import pathlib
import re
import sys
import unicodedata
import urllib.parse as url
import urllib.request as http
import xml.etree.ElementTree as xml

UTC = dt.timezone.utc
OUT = pathlib.Path(__file__).resolve().parents[1] / "data/hebrew-headlines.json"
TOPICS = {
    "economy": ('כלכלה OR ריבית OR אינפלציה', ('boi.org.il','cbs.gov.il','calcalist.co.il','globes.co.il','themarker.com','ynet.co.il','bizportal.co.il')),
    "science": ('מחקר OR מדע OR חלל', ('hayadan.org.il','davidson.weizmann.ac.il','weizmann.ac.il','space.gov.il','technion.ac.il','tau.ac.il','huji.ac.il')),
    "technology": ('טכנולוגיה OR סמארטפון OR שבבים OR תוכנה', ('gadgety.co.il','geektime.co.il','hwzone.co.il','tgspot.co.il','calcalist.co.il','ynet.co.il')),
    "consumer": ('צרכנות OR התייקרות OR ריקול OR החזרה', ('gov.il','calcalist.co.il','ynet.co.il','globes.co.il','themarker.com','mako.co.il')),
}
SOURCES = [
    ("economy","ynet כלכלה","https://www.ynet.co.il/Integration/StoryRss6.xml"),
    ("science","הידען","https://www.hayadan.org.il/feed"),
    ("technology","ynet דיגיטל","https://www.ynet.co.il/Integration/StoryRss544.xml"),
]
TRACKING = {"fbclid", "gclid", "ref", "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term"}
DANGEROUS_XML = re.compile(br'<!\s*(?:DOCTYPE|ENTITY)', re.I)
BIDI = re.compile(r'[\u202a-\u202e\u2066-\u2069]')
HEBREW = re.compile(r'[א-ת]{2,}')
WORDS = {
    "economy": r"ריבית|אינפלציה|משק|תוצר|מחירי|בורס|שקל|דולר|אבטלה|תעסוקה|גירעון|תקציב|יבוא|יצוא|מסים|כלכל|עמל|דיור|נדל.?ן|סחר",
    "science": r"חוקר|מחקר|תגלית|ניסוי|מדע|חלל|נאס|טלסקופ|גלקסי|מעבד|כוכב|ביולוג|פיזי|אקלי|ארכיאולוג|גנטי|מאובן|אסטרונ|רפואה|רובוט|מאדים|אבולוצ",
    "technology": r"טכנולוג|סמארטפון|מעבד|שבב|אייפון|אנדרואיד|תוכנ|סייבר|מחשב|אפליקצי|סמסונג|שיאומי|מצלמה|שעון חכם|בינה מלאכותית|גאדג|AI|OpenAI|Gemini|Windows|Wi-Fi",
    "consumer": r"צרכנו|ריקול|איסוף מהמדפים|החזר|יוקר המחיה|קמעונא|שופרסל|רמי לוי|התייקר|מחירי מזון|מחיר החשמל|עמל|משלוח|מבצעי|הגנת הצרכן|תעריף|אריז",
}
SKIP = re.compile(r'תקציבאי|דרושים|סמינר|כתב העת|הרצאה ל|מגזין טכנולוגיה ובידור|טור דעה')
CAP = 16
MAX_BYTES = 2_000_000

def text(s):
    return ' '.join(BIDI.sub('', html.unescape(s or '')).split())

def host(s):
    try:
        return (url.urlsplit(s).hostname or '').lower().removeprefix('www.')
    except ValueError:
        return ''

def matches(h, allowed):
    return any(h == domain or h.endswith('.'+domain) for domain in allowed)

def key(s):
    return ' '.join(re.findall(r'[\w]+', unicodedata.normalize('NFKC', s).casefold()))

def search_query(cat, terms=None):
    query, domains = TOPICS[cat]
    sites = ' OR '.join('site:'+d for d in domains)
    q = '('+(terms or query)+') ('+sites+') when:3d'
    return 'https://news.google.com/rss/search?' + url.urlencode(
        {'q':q,'hl':'he','gl':'IL','ceid':'IL:he'})

def parse(data, name, cat, now, origin=None):
    if DANGEROUS_XML.search(data):
        raise ValueError('unsafe XML type')
    root = xml.fromstring(data)
    if root.tag != 'rss' or root.find('channel') is None:
        raise ValueError('not an RSS channel')
    output = []
    for item in root.findall('./channel/item')[:100]:
        title = text(item.findtext('title'))
        href = text(item.findtext('link'))
        found = item.find('source')
        provider = host(found.get('url','')) if found is not None else ''
        label = text(found.text) if found is not None else name
        if origin:
            if not matches(host(href),(host(origin),)):
                continue
            provider = host(href)
        elif not matches(provider, TOPICS[cat][1]) or host(href) != 'news.google.com':
            continue
        if not origin and title.endswith(' - '+label):
            title = title[:-len(label)-3].strip()
        elif origin and not label:
            label = provider
        if SKIP.search(title) or not re.search(WORDS[cat], title, re.I):
            continue
        if not href.startswith('https://') or len(href)>3000 or not label or len(label)>90 or len(title)>220 or not HEBREW.search(title):
            continue
        try:
            d = email.utils.parsedate_to_datetime(item.findtext('pubDate',''))
            if not d or not d.tzinfo:
                continue
            d = d.astimezone(UTC)
        except (TypeError, ValueError, OverflowError):
            continue
        if not now-dt.timedelta(days=3) <= d <= now+dt.timedelta(minutes=10):
            continue
        if origin:
            u = url.urlsplit(href)
            opts = [(k,v) for k,v in url.parse_qsl(u.query) if k.lower() not in TRACKING]
            href = url.urlunsplit(('https',u.netloc,u.path,url.urlencode(opts),''))
        output.append({"title":title, "url":href, "source":label, "domain":provider,
            "publishedAt":d.isoformat(timespec='seconds'), "category":cat,
            "route":"rss" if origin else "search"})
    return output

def read(u, origin):
    req = http.Request(u, headers={'User-Agent':'Mozilla/5.0 (compatible; TechWebHeadlines/1.0)'})
    with http.urlopen(req, timeout=12) as p:
        if host(p.geturl()) != host(u):
            raise ValueError('feed host changed')
        data = p.read(MAX_BYTES + 1)
    if len(data)>MAX_BYTES:
        raise ValueError('feed too large')
    return data

def collect(output=OUT):
    now = dt.datetime.now(UTC)
    tasks = [(cat,name,u,u) for cat,name,u in SOURCES]
    tasks += [(cat,'חיפוש חדשות',search_query(cat),None) for cat in TOPICS]
    available = set()
    failed = []
    rows = []
    def job(v):
        cat,name,u,origin=v
        return parse(read(u,origin),name,cat,now,origin)
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        jobs={pool.submit(job,x):x for x in tasks}
        for fut in concurrent.futures.as_completed(jobs):
            cat,name,_,_=jobs[fut]
            try:
                result=fut.result()
                rows.extend(result)
                available.add(cat)
                print(f"{cat}: {name}: {len(result)}")
            except (ValueError,OSError,xml.ParseError) as e:
                failed.append({"category":cat,"source":name})
                print(f"::warning::{cat}: {name}: {type(e).__name__}",file=sys.stderr)
    if not available:
        raise SystemExit("No source fetched; preserving last snapshot")
    # Preserve recent rows when a feed fails or rotates; prefer publisher permalinks.
    if output.exists():
        prior=json.loads(output.read_text(encoding='utf-8'))
        rows.extend(x for x in prior.get('items',[]) if
            now-dt.timedelta(days=3) <= dt.datetime.fromisoformat(x['publishedAt']) <= now+dt.timedelta(minutes=10))
    rows.sort(key=lambda x:(x['route']!='rss',-dt.datetime.fromisoformat(x['publishedAt']).timestamp(),x['category'],x['url']))
    taken, titles, items, counts, per_domain = set(), set(), [], {cat:0 for cat in TOPICS}, {}
    for x in rows:
        t = key(x['title'])
        cat = x['category']
        if counts[cat] >= CAP or x['url'] in taken or t in titles or SKIP.search(x['title']) or not re.search(WORDS[cat], x['title'], re.I):
            continue
        bucket=(cat,x['domain'])
        if per_domain.get(bucket,0)>=8:
            continue
        per_domain[bucket]=per_domain.get(bucket,0)+1
        taken.add(x['url']); titles.add(t); counts[cat]+=1; items.append(x)
    items.sort(key=lambda x:(x['publishedAt'],x['url']),reverse=True)
    result={"checkedAt":now.isoformat(timespec='seconds'),"available":sorted(available),
            "sourceFailures":sorted(failed,key=lambda x:(x['category'],x['source'])),"items":items}
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(counts)

if __name__ == '__main__':
    collect()
