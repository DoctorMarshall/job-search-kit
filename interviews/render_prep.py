#!/usr/bin/env python3
"""Render interview-prep markdown files to self-contained HTML next to them and open them.

  python3 render_prep.py FILE.md [FILE.md ...] [--no-open]

Same look as earlier prep pages (marked + github-markdown-css from CDN). Links to
other .md files are rewritten to .html so the day brief links to the prep pages.
"""
import json, os, re, subprocess, sys

TPL = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>
<script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/github-markdown-css/github-markdown-light.min.css">
<style>body{{max-width:900px;margin:40px auto;padding:0 24px}} .markdown-body{{font-size:16px}}
.markdown-body blockquote{{color:#1f2328;border-left-color:#0969da;background:#f6f8fa;padding:8px 16px}}</style></head>
<body><article class="markdown-body" id="c"></article>
<script>document.getElementById("c").innerHTML=marked.parse({md});</script></body></html>"""

def render(path):
    md = open(path, encoding="utf-8").read()
    md = re.sub(r"\]\(([^)]+)\.md\)", r"](\1.html)", md)
    m = re.search(r"^# (.+)$", md, re.M)
    out = os.path.splitext(path)[0] + ".html"
    open(out, "w", encoding="utf-8").write(TPL.format(title=(m.group(1) if m else "prep"), md=json.dumps(md)))
    return out

if __name__ == "__main__":
    files = [a for a in sys.argv[1:] if not a.startswith("--")]
    outs = [render(f) for f in files]
    for o in outs: print(o)
    if "--no-open" not in sys.argv:
        for o in outs: subprocess.run(["open", o])
