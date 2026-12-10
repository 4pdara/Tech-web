#!/usr/bin/env python3
"""Read-only model release discovery; no AI, credentials, or website writes."""
import concurrent.futures as cf
import datetime as d
import email.utils
import html
from html.parser import HTMLParser
import json
import pathlib
import re
import sys
from urllib import parse, request
import xml.etree.ElementTree as ET

UTC=d.timezone.utc
ORGS=("allenai","google","Qwen","nvidia","ideogram-ai","black-forest-labs","mistralai",
      "microsoft","meta-llama","MiniMaxAI","CohereLabs","deepseek-ai","openai","AmphionLive")
GITHUB=("black-forest-labs/flux","QwenLM/Qwen3","MiniMax-AI/MiniMax-M4","huggingface/diffusers")
FEEDS=("https://openai.com/news/rss.xml","https://deepmind.google/blog/rss.xml")
BFL="https://bfl.ai"
WEIGHTS=re.compile(r'(\.safetensors|\.gguf|\.pth|\.ckpt|\.onnx|pytorch_model.*\.bin)$',re.I)
NEWS=re.compile(r'\b(?:gemini|imagen|veo|codex|gpt|magenta|flux|whisper|gemma|weights)\b|\b(?:model|models)\b',re.I)
WEIGHT_EVENT=re.compile(r'copy checkpoint|(?:upload|release|publish|add).{0,80}(?:safetensors|gguf|checkpoint|weights)',re.I)
IDEO=re.compile(r'^ideogram-ai/ideogram-(\d+\.\d+)-dev(?:-fp8|-nf4|-comfy)?$',re.I)
MONTHS="January February March April May June July August September October November December".split()
START=d.datetime.fromisoformat(sys.argv[1]) if len(sys.argv)>2 else d.datetime.now(UTC)-d.timedelta(days=1)
END=d.datetime.fromisoformat(sys.argv[2]) if len(sys.argv)>2 else START+d.timedelta(days=1)
if START.utcoffset() is None or END.utcoffset() is None or not d.timedelta(0)<END-START<=d.timedelta(days=3):
    raise SystemExit("Explicit UTC offset and window of up to 3 days required")
def get(u):
    with request.urlopen(request.Request(u,headers={"User-Agent":"TechWeb-ModelWatch/1.0","Accept":"*/*"}),timeout=12) as f:
        b=f.read(4_000_001)
    if len(b)>4_000_000: raise ValueError("response too large")
    return b
def at(s):
    if not s:return None
    if re.fullmatch(r'\d{4}-\d\d-\d\d',s):
        return d.datetime.fromisoformat(s).replace(tzinfo=UTC)
    try:t=d.datetime.fromisoformat(s.replace("Z","+00:00"))
    except ValueError:
        try:t=email.utils.parsedate_to_datetime(s)
        except (TypeError,ValueError):return None
    if t and t.tzinfo:return t.astimezone(UTC)
def inside(s):
    t=at(s)
    if not t:return False
    if re.fullmatch(r'\d{4}-\d\d-\d\d',s):
        return START<=t and t+d.timedelta(days=1)<=END
    return START<=t<END
def day_overlaps(s):
    t=at(s)
    return bool(t and t<END and t+d.timedelta(days=1)>START)
def row(name,link,when,kind,organization):
    p=parse.urlsplit(link)
    if p.scheme!="https" or not p.hostname:return None
    return dict(name=html.unescape(name).strip(),url=link,date=when,kind=kind,source=organization)
def hf(org):
    res=[]
    q=parse.urlencode(dict(author=org,limit=28,sort="lastModified",direction=-1,full="true"))
    items=json.loads(get("https://huggingface.co/api/models?"+q))
    if not isinstance(items,list):raise ValueError("unexpected Hugging Face response")
    for m in items:
        name=m.get("id") or m.get("modelId")
        created=m.get("createdAt")
        if not name or not name.lower().startswith(org.lower()+'/'):continue
        modified=m.get("lastModified")
        if not (inside(created) or inside(modified)):continue
        files=[a.get("rfilename","") for a in m.get("siblings",[])]
        if not any(WEIGHTS.search(a) for a in files):
            # Some listing responses omit siblings; use the public model endpoint.
            try:
                details=json.loads(get("https://huggingface.co/api/models/"+parse.quote(name,safe='/')))
                files=[x.get("rfilename","") for x in details.get("siblings",[])]
            except (OSError,ValueError):files=[]
        if not any(WEIGHTS.search(a) for a in files):continue
        kind="gguf-repository" if any(f.lower().endswith(".gguf") for f in files) and not any(f.endswith(".safetensors") for f in files) else "weights-repository"
        link="https://huggingface.co/"+parse.quote(name,safe='/')
        if inside(created):
            res.append(row(name,link,created,kind,"Hugging Face / "+org))
            continue
        try:
            commits=json.loads(get("https://huggingface.co/api/models/"+parse.quote(name,safe='/')+"/commits/main"))
            match=next((x for x in commits if inside(x.get("date")) and WEIGHT_EVENT.search(x.get("title",""))),None)
            if match:
                res.append(row(name,link,match["date"],"weight-change","Hugging Face / "+org))
        except (OSError,ValueError,TypeError):pass
        family=IDEO.fullmatch(name)
        if family and m.get("gated"):
            page=f"https://ideogram.ai/models/{family[1]}-dev/"
            try:
                raw=get(page).decode("utf-8","replace")
                mdate=re.search(r'"datePublished"\s*:\s*"(\d{4}-\d\d-\d\d)(?:[^"]*)"',raw)
                if mdate and day_overlaps(mdate[1]):
                    res.append(row(f"Ideogram {family[1]} Dev",page,mdate[1],"publisher-date-only","Ideogram"))
            except (OSError,ValueError):pass
    return res
def github(repo):
    rows=json.loads(get("https://api.github.com/repos/"+repo+"/releases?per_page=8"))
    return [row(x.get("name") or x["tag_name"],x["html_url"],x["published_at"],
                "github-prerelease" if x.get("prerelease") else "github-release","GitHub / "+repo)
            for x in rows if not x.get("draft") and inside(x.get("published_at"))]
def feed(u):
    raw=get(u)
    if re.search(br'<!\s*(DOCTYPE|ENTITY)',raw,re.I):raise ValueError("unsafe XML")
    root=ET.fromstring(raw);res=[]
    for x in root.findall("./channel/item"):
        t=x.findtext("pubDate"); name=x.findtext("title","")
        if inside(t) and NEWS.search(name):
            res.append(row(name,x.findtext("link",""),t,"publisher-announcement",parse.urlsplit(u).hostname))
    if not root.findall("./channel/item"):raise ValueError("empty or non-RSS feed")
    return res
class Cards(HTMLParser):
    def __init__(self):
        super().__init__(); self.links=[]; self.active=None
    def handle_starttag(self,tag,attrs):
        if tag!="a":return
        href=dict(attrs).get("href","")
        if re.fullmatch(r'(/blog/[a-z0-9-]+/?|https://bfl\.ai/blog/[a-z0-9-]+/?)',href):
            self.active=[parse.urljoin(BFL,href),[]]
    def handle_data(self,s):
        if self.active:self.active[1].append(s)
    def handle_endtag(self,t):
        if t=="a" and self.active:
            self.links.append((self.active[0]," ".join(self.active[1]).strip()))
            self.active=None
def bfl(_):
    extractor=Cards();extractor.feed(get(BFL+"/blog").decode("utf-8","replace"))
    if not extractor.links:raise ValueError("blog links missing")
    result=[]
    unique=set()
    rx=r'('+'|'.join(MONTHS)+r')\s+(\d{1,2}),\s+(20\d{2})'
    for link,title in extractor.links:
        m=re.search(rx,title)
        if not m or not NEWS.search(title) or link in unique:continue
        day=f"{m[3]}-{MONTHS.index(m[1])+1:02d}-{int(m[2]):02d}"
        if day_overlaps(day):
            result.append(row(re.sub(rx,'',title),link,day,"publisher-announcement" if inside(day) else "publisher-date-only","Black Forest Labs"))
            unique.add(link)
    if not any(re.search(rx,title) for _,title in extractor.links):raise ValueError("dates not found in blog cards")
    return result
def run():
    jobs=[(hf,x) for x in ORGS]+[(github,x) for x in GITHUB]+[(feed,u) for u in FEEDS]+[(bfl,BFL)]
    done=[];errors=[];found={}
    with cf.ThreadPoolExecutor(max_workers=10) as pool:
        fs={pool.submit(fn,arg):arg for fn,arg in jobs}
        for job in cf.as_completed(fs):
            arg=fs[job]
            try:
                for x in job.result():
                    if x:found[x["url"]]=x
                done.append(arg)
            except (OSError,ValueError,KeyError,TypeError,ET.ParseError) as ex:
                errors.append(f'{arg}: {type(ex).__name__}')
    final=dict(start=START.isoformat(),end=END.isoformat(),sourcesOK=sorted(done),sourceFailures=sorted(errors),candidates=sorted(found.values(),key=lambda x:(x["date"],x["name"]),reverse=True))
    pathlib.Path("model-watch-results.json").write_text(json.dumps(final,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(final,ensure_ascii=False,indent=2))
    if not done:raise SystemExit(1)
if __name__=="__main__":run()
