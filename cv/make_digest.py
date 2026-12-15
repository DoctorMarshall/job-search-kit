#!/usr/bin/env python3
"""Write _profile/DIGEST.md: confirmed facts only, compact, for builder/reviewer agents.
Run: python3 cv/make_digest.py   (reads and writes CV_PROFILE_DIR from personal/jobkit_settings.py)"""
import os, sys, collections
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobkit import S, path
HERE = path("CV_PROFILE_DIR")   # profile data folder (master-profile.yaml in, DIGEST.md out)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '.pydeps'))
sys.path.insert(0, os.path.join(HERE, '.pydeps'))
import yaml
d = yaml.safe_load(open(os.path.join(HERE, 'master-profile.yaml'), encoding='utf-8'))
GENERIC = set(S.DIGEST_GENERIC_PREFIXES)   # id prefixes that are shared, not role-specific
groups = collections.OrderedDict(); role_specific = collections.Counter(); banned = []
def walk(o, ctx=''):
    if isinstance(o, dict):
        if 'id' in o and ('text' in o or 'title' in o):
            pref = o['id'].split('-')[0]
            st = o.get('status')
            if st == 'banned':
                banned.append(f"{o['id']}: {o.get('text') or o.get('title')}")
            elif st == 'confirmed':
                if pref not in GENERIC:
                    role_specific[pref] += 1
                else:
                    g = o.get('employer') or o.get('group') or ctx or pref
                    tags = ','.join(o.get('tags', [])[:4])
                    txt = o.get('text') or (o.get('title', '') + (' ' + o.get('dates_cv', '') if o.get('dates_cv') else ''))
                    if 'labels' in o: txt = f"{o.get('value')} | labels: " + '; '.join(f"{k}={v}" for k, v in o['labels'].items())
                    groups.setdefault(g, []).append(f"- {o['id']}: {txt}" + (f"  [{tags}]" if tags else ''))
        for k, v in o.items():
            walk(v, k if isinstance(v, list) else ctx)
    elif isinstance(o, list):
        for x in o: walk(x, ctx)
walk(d)
out = ["# DIGEST: confirmed facts (generated from master-profile.yaml; do not edit by hand)",
       "Use these ids in role-analysis.yaml. Shortened variants exist for some ids; the generator picks them.",
       "Role-specific variants created by earlier builders are omitted (prefixes: " + ', '.join(f"{k}({v})" for k, v in role_specific.most_common()) + "); grep master-profile.yaml for them only if needed.", ""]
for g, items in groups.items():
    out.append(f"## {g}"); out += items; out.append("")
out.append("## capability presets")
for k, v in (d.get('capability_presets') or {}).items():
    out.append(f"- {k}: {v.get('label')} = {', '.join(v.get('items', []))}")
out += ["", "## banned (never use)"] + [f"- {b}" for b in banned]
p = os.path.join(HERE, 'DIGEST.md'); open(p, 'w').write('\n'.join(out) + '\n')
print(p, len('\n'.join(out)), 'chars')
