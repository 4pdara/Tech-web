import json
from pathlib import Path
from urllib.parse import urlsplit

p=Path("model-watch-results.json")
data=json.loads(p.read_text())
expected={
  "FLUX 3.1 Video":"https://bfl.ai/blog/flux-3-1-video",
  "Ideogram 4.6 Dev":"https://ideogram.ai/models/4.6-dev",
  "LitAgent Single SFT 9B":"https://huggingface.co/allenai/LitAgent-Single-SFT-9B-lgb6a0-2n-12-04-2026",
}
seen={x["url"].rstrip("/"):x["kind"] for x in data["candidates"]}
lines=["## Model watch pilot","",
       f"Sources reachable: {len(data['sourcesOK'])}. Source errors: {len(data['sourceFailures'])}. Signals: {len(data['candidates'])}.",
       "", "| Archive entry | Signal |", "| --- | --- |"]
for name,url in expected.items():
    lines.append(f"| {name} | {seen.get(url,'not found')} |")
print("\n".join(lines))
from os import environ
if environ.get("GITHUB_STEP_SUMMARY"):
    with open(environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:
        f.write("\n".join(lines)+"\n")
