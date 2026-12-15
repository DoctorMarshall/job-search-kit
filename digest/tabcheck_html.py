#!/usr/bin/env python3
"""Render a TAB-CHECK-<date>.md (grade | title | company | where | pay | reason | url)
into a browser page like the daily digest, then open it.
Usage: tabcheck_html.py [path-to-TAB-CHECK.md]   (default: newest in CV_INBOX from personal settings)"""
import glob, html, os, re, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobkit import path

inbox = path("CV_INBOX")
src = sys.argv[1] if len(sys.argv) > 1 else max(glob.glob(f"{inbox}/TAB-CHECK-*.md"), key=os.path.getmtime)
date = re.search(r"(\d{4}-\d{2}-\d{2})", src).group(1)
order = {"A": 0, "B": 1, "C": 2, "skip": 3, "unreadable": 4}
rows = []
for line in open(src, encoding="utf-8"):
    p = [x.strip() for x in line.strip().lstrip("-* ").split("|")]
    if len(p) >= 7 and p[0] in order:
        rows.append(p[:6] + [p[-1]])
rows.sort(key=lambda r: order[r[0]])
count = {g: sum(r[0] == g for r in rows) for g in order}
e = html.escape
trs = "".join(
    f"<tr class='g{e(r[0])}'><td><b>{e(r[0])}</b></td><td><a href='{e(r[6])}' target='_blank'>{e(r[1])}</a></td>"
    f"<td>{e(r[2])}</td><td>{e(r[3])}</td><td>{e(r[4])}</td><td>{e(r[5])}</td></tr>" for r in rows)
page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Tabs checked {date}</title><style>
body{{font:14px -apple-system,system-ui,sans-serif;margin:24px;color:#222}}h1{{margin:0 0 4px}}
.sub{{color:#666;margin-bottom:16px}}table{{border-collapse:collapse;width:100%}}
th,td{{padding:6px 8px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}}th{{background:#fafafa}}
tr.gA td:first-child{{color:#0a7d32}}tr.gB td:first-child{{color:#2b6cb0}}tr.gC td:first-child{{color:#b7791f}}
tr.gskip,tr.gunreadable{{color:#999}}tr.gskip a,tr.gunreadable a{{color:#999}}
.f button{{margin-right:6px}}</style></head><body>
<h1>Chrome tabs checked {date}</h1>
<div class="sub">{len(rows)} postings · A {count['A']} · B {count['B']} · C {count['C']} · skip {count['skip']} · unreadable {count['unreadable']}. Source: {e(src)}</div>
<div class="f">Show: <button onclick="f('')">all</button><button onclick="f('AB')">A + B</button><button onclick="f('A')">A</button></div><br>
<table><tr><th>Fit</th><th>Role</th><th>Company</th><th>Where</th><th>Pay</th><th>Why</th></tr>{trs}</table>
<script>function f(g){{document.querySelectorAll('tr[class^=g]').forEach(r=>{{const k=r.className.slice(1);
r.style.display=!g||g.includes(k)&&k.length==1?'':'none'}})}}</script></body></html>"""
out = os.path.expanduser("~/job-digest/reports/tabs-" + os.path.basename(src)[10:-3] + ".html")
open(out, "w", encoding="utf-8").write(page)
print(f"{len(rows)} rows -> {out}")
subprocess.run(["open", out])
