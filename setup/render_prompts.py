#!/usr/bin/env python3
"""Fill the placeholders in cv/prompts/*.md with your paths and install them.

    python3 setup/render_prompts.py            # writes BUILDER_BRIEF, Herdr reviewer templates, the cv-builder skill
    python3 setup/render_prompts.py --dry      # print where each would go, write nothing
    python3 setup/render_prompts.py --out DIR  # write all into DIR instead (to inspect)

Never overwrites an existing file unless --force is given. Placeholders: <KIT> <CV_ROOT> <CV_PROFILE_DIR> <CV_INBOX>.
"""
import os, sys

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
from jobkit import path  # noqa: E402

subs = {"<KIT>": KIT, "<CV_ROOT>": path("CV_ROOT"), "<CV_PROFILE_DIR>": path("CV_PROFILE_DIR"), "<CV_INBOX>": path("CV_INBOX")}
targets = {"BUILDER-BRIEF.md": path("BUILDER_BRIEF"),
           "cv-reviewer.md": os.path.expanduser("~/.config/herdr-core/templates/cv-reviewer.md"),
           "cv-reviewer-lite.md": os.path.expanduser("~/.config/herdr-core/templates/cv-reviewer-lite.md"),
           "cv-builder-SKILL.md": os.path.expanduser("~/.claude/skills/cv-builder/SKILL.md")}
args = sys.argv[1:]
out_dir = args[args.index("--out") + 1] if "--out" in args else None
for name, dest in targets.items():
    if out_dir:
        dest = os.path.join(out_dir, name)
    text = open(os.path.join(KIT, "cv", "prompts", name), encoding="utf-8").read()
    for k, v in subs.items():
        text = text.replace(k, v)
    if "--dry" in args:
        print(f"would write {dest}"); continue
    if os.path.exists(dest) and "--force" not in args:
        print(f"skip (exists, use --force): {dest}"); continue
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    open(dest, "w", encoding="utf-8").write(text)
    print(f"wrote {dest}")
