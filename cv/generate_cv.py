#!/usr/bin/env python3
"""Generate the candidate's 2-page 'Annual Report' CV from the master profile and a role analysis.

    python3 generate_cv.py path/to/role-analysis.yaml [--out DIR] [--master PATH] [--no-pdf]

What it does
  * loads master-profile.yaml and role-analysis.yaml
  * uses ONLY facts with status `confirmed`. banned / unconfirmed / linkedin facts never reach the CV.
    Non-confirmed facts that match the role (tags or ATS keywords) are listed as QUESTIONS for the candidate.
  * selects and orders bullets (pins first, then best score), builds the HTML with the design in
    design/ (annual-report.css + design.py)
  * lint: em dashes, ban_patterns from the master, never_claim_terms from the role analysis
  * renders with headless Chrome and measures the free space above the footer/consent on each page
    (must be >= fit.min_free_mm, default 3). If a page overflows it shortens, then drops, the lowest-priority
    bullets and retries, and reports what it changed
  * saves any existing source/cv.html (and PDF) to source/history/ with a timestamp before overwriting
  * writes generation-report.md next to the PDF

Dependencies: Python 3.9+, PyYAML, Google Chrome. PyYAML is looked up in ./.pydeps then in
<CV_PROFILE_DIR>/.pydeps and, if missing, installed with `pip --target ./.pydeps` (local files only,
nothing about the candidate is sent anywhere; pip only downloads the PyYAML package).
Paths, photo and the employer order come from personal/jobkit_settings.py (see README.md).
"""
import argparse, copy, datetime, html, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from jobkit import S, path  # noqa: E402
PROFILE_DIR = path("CV_PROFILE_DIR")
PYDEPS = [os.path.join(HERE, ".pydeps"), os.path.join(PROFILE_DIR, ".pydeps")]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PHOTO = path("CV_PHOTO")
DEFAULT_MASTER = os.path.join(PROFILE_DIR, "master-profile.yaml")
PAGE1_ROLES, PAGE2_ROLES = list(S.CV_PAGE1_ROLES), list(S.CV_PAGE2_ROLES)   # employer role ids, in CV order


def import_yaml():
    for p in PYDEPS:
        if os.path.isdir(os.path.join(p, "yaml")) and p not in sys.path:
            sys.path.insert(0, p)
    try:
        import yaml
        return yaml
    except ImportError:
        pass
    print("PyYAML missing: installing into", PYDEPS[0], file=sys.stderr)
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--target", PYDEPS[0], "pyyaml"], check=True)
    sys.path.insert(0, PYDEPS[0])
    import yaml
    return yaml


yaml = import_yaml()

# The approved design: CSS file, EXTRA_CSS and the measuring script.
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(HERE, "design"))
import design as BC  # noqa: E402

e = html.escape
EM_DASH = "—"

# Style v2 (1 Dec 2026): easier to skim, larger type, no letter-spaced text that ATS/pdftotext
# reads as "P L AT F O R M", no decorative eyebrow strip on page 1. Overrides the shared CSS (read only).
STYLE_V2_CSS = """
body { font-size: 9.7pt; line-height: 1.48; }
.profile { font-size: 10.3pt; line-height: 1.5; }
li { margin-bottom: 1.5mm; }
.strip2 .r, .foot, .foot span { letter-spacing: .3pt !important; }
.stat .l { font-size: 7.8pt; }
.stat .v { font-size: 22pt; }
"""
BULLET_MAX = 200   # characters: about two lines at 9.7pt
PROFILE_MAX = 340


# ----------------------------------------------------------------------------- master index
class Master:
    def __init__(self, path):
        self.path = path
        self.d = yaml.safe_load(open(path, encoding="utf-8"))
        self.items = {}      # id -> item dict (every fact-like thing)
        self.kind = {}       # id -> kind label
        self.role_of = {}    # fact id -> master role/project id
        for f in self.d.get("facts", []):
            self._add(f, "fact", f.get("employer"))
        for p in self.d.get("projects", []):
            for f in p.get("facts", []):
                f.setdefault("project", p["id"])
                self._add(f, "project_fact", p["id"])
        for k, kind in (("profile_sentences", "profile"), ("stats", "stat"), ("skills", "skill"),
                        ("gap_entries", "gap"), ("languages", "language")):
            for f in self.d.get(k, []):
                self._add(f, kind, None)
        self.roles = {}
        for emp in self.d.get("employers", []):
            for r in emp.get("roles", []):
                self.roles[r["id"]] = dict(r, employer=emp["name"])
        self.projects = {p["id"]: p for p in self.d.get("projects", [])}
        self.presets = self.d.get("capability_presets", {})
        self.ban = [(re.compile(b["pattern"], re.I), b["reason"]) for b in self.d.get("ban_patterns", [])]

    def _add(self, f, kind, parent):
        if f["id"] in self.items:
            sys.exit(f"duplicate id in master profile: {f['id']}")
        self.items[f["id"]] = f
        self.kind[f["id"]] = kind
        self.role_of[f["id"]] = parent

    def status(self, i):
        return self.items[i]["status"]


# ----------------------------------------------------------------------------- selection
def score(f, tw, kws):
    s = float(f.get("weight", 3))
    rel = sum(tw.get(t, 0) for t in f.get("tags", []))
    text = f["text"].lower()
    kwhits = sum(1 for k in kws if k.lower() in text)
    return s + rel + 1.5 * kwhits, rel + kwhits


def shorts(f):
    s = f.get("short")
    if not s:
        return []
    return [s] if isinstance(s, str) else list(s)


class Bullet:
    def __init__(self, f, sc, pinned, must, order):
        self.id, self.f, self.score, self.pinned, self.must, self.order = f["id"], f, sc, pinned, must, order
        self.level = 0           # 0 = canonical, n = nth short variant
        self.shorts = shorts(f)

    @property
    def text(self):
        return self.f["text"] if self.level == 0 else self.shorts[self.level - 1]

    def can_shorten(self):
        return self.level < len(self.shorts)


def pick(master, ids_pool, spec, tw, kws, notes, label):
    """Pick bullets for one role/project. ids_pool: candidate fact ids (all statuses) for auto fill."""
    spec = spec or {}
    pins, exclude = spec.get("pin", []), set(spec.get("exclude", []))
    must = set(spec.get("must", []))
    mx = spec.get("max_bullets", 99 if spec.get("fill", "auto") is False else 6)
    chosen, covered, slots = [], set(), set()
    for n, i in enumerate(pins):
        if i not in master.items:
            sys.exit(f"[{label}] pinned id not in master profile: {i}")
        if master.status(i) != "confirmed":
            notes["blocked_pins"].append((label, i, master.status(i), master.items[i]["text"]))
            continue
        f = master.items[i]
        chosen.append(Bullet(f, 1000 - n, True, i in must, n))
        covered |= set(f.get("covers", []))
        if f.get("slot"):
            slots.add(f["slot"])
    for b in chosen:
        if b.id in covered and b.id not in [x for x in pins if x == b.id and False]:
            notes["warnings"].append(f"[{label}] pinned {b.id} is also covered by another pinned fact")
    if spec.get("fill", "auto") is not False:
        cands = []
        for i in ids_pool:
            f = master.items[i]
            if f["status"] != "confirmed" or i in exclude or i in pins or f.get("auto") is False:
                continue
            sc, rel = score(f, tw, kws)
            if rel <= 0:
                continue
            cands.append((sc, i))
        for sc, i in sorted(cands, reverse=True):
            if len(chosen) >= mx:
                break
            f = master.items[i]
            if i in covered or (f.get("slot") and f["slot"] in slots):
                continue
            chosen.append(Bullet(f, sc, False, i in must, 500))
            covered |= set(f.get("covers", []))
            if f.get("slot"):
                slots.add(f["slot"])
    chosen = [b for b in chosen if b.id not in (covered - {x.id for x in chosen if x.pinned})] if False else chosen
    # fact covered by an auto/pinned fact picked later: drop the covered one (unless pinned)
    cov_all = set()
    for b in chosen:
        cov_all |= set(b.f.get("covers", []))
    chosen = [b for b in chosen if b.pinned or b.id not in cov_all]
    pinned = [b for b in chosen if b.pinned]
    rest = sorted([b for b in chosen if not b.pinned], key=lambda b: -b.score)
    out = (pinned + rest)[:max(mx, len(pinned))]
    return out


# ----------------------------------------------------------------------------- model
def build_model(master, ra, notes):
    cv = ra["cv"]
    an = ra.get("analysis", {}) or {}
    tw = an.get("tag_weights", {}) or {}
    kws = an.get("ats_keywords", []) or []
    M = {"tag": cv["tag"], "role_line": cv["role_line"], "eyebrow": cv.get("eyebrow", "")}
    P = master.d["person"]
    contact = cv.get("contact") or {}
    M["contact1"] = contact.get("line1") or [P["phone"], f'<a href="mailto:{P["email"]}">{P["email"]}</a>',
                                              f'<a href="{P["linkedin_url"]}">{P["linkedin"]}</a>']
    M["contact2"] = contact.get("line2") or P["default_contact_line2"]

    # stats
    M["stats"] = []
    for s in cv["stats"]:
        st = master.items.get(s["id"]) or sys.exit(f"unknown stat {s['id']}")
        if st["status"] != "confirmed":
            sys.exit(f"stat {s['id']} is {st['status']}, cannot be used")
        M["stats"].append((st["value"], st["labels"][s.get("label", "default")], s["id"]))
    if not 2 <= len(M["stats"]) <= 4:
        sys.exit("2 to 4 stats are required (style v2: 3 strong ones is best; never pad with small numbers)")

    # profile
    prof = cv["profile"]
    if prof.get("text_override"):
        M["profile"] = prof["text_override"]
        M["profile_ids"] = ["(text_override)"]
    else:
        parts = []
        for i in prof["sentences"]:
            if master.status(i) != "confirmed":
                sys.exit(f"profile sentence {i} is {master.status(i)}, cannot be used")
            parts.append(master.items[i]["text"])
        M["profile"] = " ".join(parts)
        M["profile_ids"] = list(prof["sentences"])

    # gap row
    g = master.items[cv["gap"]]
    if g["status"] != "confirmed":
        sys.exit("gap entry must be confirmed")
    M["gap"] = g
    # style v2: optional bullets under the career-break row (e.g. side-project facts), so page 1 shows current work
    gb = cv.get("gap_bullets") or []
    for i in gb:
        if master.status(i) != "confirmed":
            sys.exit(f"gap bullet {i} is {master.status(i)}, cannot be used")
    M["gap_bullets"] = [master.items[i].get("text") for i in gb] or None

    # experience
    exp = cv.get("experience", {})
    M["exp"] = {}
    for rid in PAGE1_ROLES + PAGE2_ROLES:
        pool = [f["id"] for f in master.d["facts"] if f.get("employer") == rid]
        spec = exp.get(rid, {"fill": "auto", "max_bullets": 3})
        M["exp"][rid] = {"bullets": pick(master, pool, spec, tw, kws, notes, rid),
                         "min": spec.get("min_bullets", 1), "spec": spec}

    # capabilities
    M["caps"] = []
    for row in cv["capabilities"]:
        if "preset" in row:
            pr = master.presets[row["preset"]]
            label, ids = pr["label"], pr["items"]
        else:
            label, ids = row["label"], row["items"]
        texts = []
        for ref in ids:
            iid, _, var = ref.partition("@")
            it = master.items.get(iid)
            if it is None:
                sys.exit(f"capability item not in master profile: {iid}")
            if it["status"] != "confirmed":
                notes["skipped_caps"].append((label, iid, it["status"], it.get("text") or it.get("cv")))
                continue
            t = (it.get("variants", {}) or {}).get(var) if var else None
            texts.append(t or it.get("text") or it.get("cv"))
        if texts:
            M["caps"].append({"label": label, "items": texts, "optional": bool(row.get("optional"))})

    # projects
    M["projects"] = []
    for ps in cv.get("projects", []):
        pr = master.projects[ps["id"]]
        if pr["status"] != "confirmed":
            notes["blocked_pins"].append(("project", pr["id"], pr["status"], pr["name"]))
            continue
        pool = [f["id"] for f in pr["facts"]]
        bl = pick(master, pool, ps, tw, kws, notes, "project " + ps["id"])
        if bl:
            M["projects"].append({"id": ps["id"], "name": pr["name"], "date": pr["dates_cv"], "stack": pr["stack"],
                                  "bullets": bl, "optional": bool(ps.get("optional"))})

    # education and languages come from the master
    M["edu"] = master.d["education"][0]
    return M


# ----------------------------------------------------------------------------- rendering
def ul(items):
    return "<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>"


def row(when, title, org, bullets, now=False):
    org_html = f'<div class="org">{org}</div>' if org else ""
    cls = " now" if now else ""
    if not bullets:
        return f'<div class="row"><div class="when{cls}">{e(when)}</div><div><h3>{e(title)}</h3></div></div>'
    return (f'<div class="row"><div class="when{cls}">{e(when)}</div><div><h3>{e(title)}</h3>{org_html}'
            f'{ul([e(b) for b in bullets])}</div></div>')


def cap_row(k, items):
    cells = " ".join(f'<span class="nw">{e(x)}&nbsp;·</span>' for x in items[:-1])
    cells += (" " if items[:-1] else "") + f'<span class="nw">{e(items[-1])}</span>'
    return f'<tr><td class="k">{e(k)}</td><td>{cells}</td></tr>'


def render_html(master, M):
    roles = master.roles
    P = master.d["person"]
    name = P["name"]
    g = M["gap"]
    b = lambda rid: [x.text for x in M["exp"][rid]["bullets"]]
    r = lambda rid: roles[rid]
    role_row = lambda rid: row(r(rid)["dates_cv"], r(rid)["display_title"], r(rid)["org_line"], b(rid))
    exp1 = (row(g["dates_cv"], g["title"], "", M.get("gap_bullets") or g["bullets"], now=True)
            + "".join(role_row(rid) for rid in PAGE1_ROLES))
    exp2 = "".join(role_row(rid) for rid in PAGE2_ROLES)
    n_stats = len(M["stats"])
    stats = "".join(f'<div class="stat"><div class="v">{e(v)}</div><div class="l">{e(l)}</div></div>' for v, l, _ in M["stats"])
    c1 = "".join(f"<span>{x}</span>" for x in M["contact1"])
    c2 = "".join(f"<span>{e(x)}</span>" for x in M["contact2"])
    caps = "".join(cap_row(c["label"], c["items"]) for c in M["caps"])
    projects = "".join(
        f'<div class="row"><div class="when">{e(p["date"])}</div><div><h3>{e(p["name"])}<span class="stack">{e(p["stack"])}</span></h3>'
        f'{ul([e(x.text) for x in p["bullets"]])}</div></div>' for p in M["projects"])
    ed = M["edu"]
    edu = (f'<div class="row"><div class="when">{e(ed["dates_cv"])}</div><div><h3>{e(ed["institution"])}</h3>'
           f'<div class="org">{e(ed["line"])}</div></div></div>')
    foot = lambda n: f'<div class="foot"><span>{name}</span><span>{n} / 2</span></div>'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>CV - {name} - {e(M['tag'])}</title>
<!-- Generated by job-search-kit cv/generate_cv.py. Edit role-analysis.yaml or master-profile.yaml, not this file. -->
<link href="https://fonts.googleapis.com/css2?family=Libre+Caslon+Text:ital,wght@0,400;0,700;1,400&family=Libre+Franklin:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<style>
{BC.CSS}{BC.EXTRA_CSS}{STYLE_V2_CSS}</style></head>
<body>

<div class="page page1">
  <div class="content">
    <div class="head">
      <div>
        <h1>{name}</h1>
        <div class="role">{e(M['role_line'])}</div>
        <div class="contact">{c1}</div>
        <div class="contact">{c2}</div>
      </div>
      <img class="photo" src="photo1.jpeg" alt="">
    </div>
    <div class="stats" style="grid-template-columns: repeat({n_stats}, 1fr)">{stats}</div>
    <section><h2><span class="no">01</span>Profile</h2><p class="profile">{M['profile']}</p></section>
    <section><h2><span class="no">02</span>Experience</h2>{exp1}</section>
  </div>
  {foot(1)}
</div>

<div class="page page2">
  <div class="content">
    <div class="strip2"><span class="n">{name}</span><span class="r">{e(M['tag'])}</span></div>
    <section><h2><span class="no">02</span>Experience <span class="cont">continued</span></h2>{exp2}</section>
    <section><h2><span class="no">03</span>Capabilities</h2><table>{caps}</table></section>
    {('<section><h2><span class="no">04</span>Personal Projects</h2>' + projects + '</section>') if M["projects"] else ''}
    <section><h2><span class="no">{'05' if M["projects"] else '04'}</span>Education</h2>{edu}</section>
  </div>
  <p class="consent">{e(P['consent_clause'])}</p>
  {foot(2)}
</div>

</body></html>
"""


def plain_text(page):
    t = re.sub(r"<style>.*?</style>", " ", page, flags=re.S)
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t))


def lint(master, ra, page):
    text = plain_text(page)
    errs = []
    if EM_DASH in page:
        errs.append("em dash found in generated CV")
    for rx, why in master.ban:
        m = rx.search(text)
        if m:
            errs.append(f"banned pattern '{m.group(0)}': {why}")
    for pat in (ra.get("analysis", {}) or {}).get("never_claim_terms", []) or []:
        m = re.search(pat, text, re.I)
        if m:
            errs.append(f"never_claim_terms hit '{m.group(0)}' (role analysis gap)")
    prof = re.search(r'<p class="profile">(.*?)</p>', page, re.S)
    if prof:
        ptxt = plain_text(prof.group(1)).strip()
        if re.search(r"parental leave|career break|since august|since september", ptxt, re.I):
            errs.append("style v2: the profile must not mention the career break (it stays in the timeline)")
        if len(ptxt) > PROFILE_MAX:
            errs.append(f"style v2: profile is {len(ptxt)} chars, max {PROFILE_MAX} (2-3 lines)")
    for li in re.findall(r"<li>(.*?)</li>", page, re.S):
        t = plain_text(li).strip()
        if len(t) > BULLET_MAX:
            errs.append(f"style v2: bullet over {BULLET_MAX} chars ({len(t)}): split it or cut to one idea: '{t[:70]}...'")
    if re.search(r"<li>\s*<b>", page):
        errs.append("bold-label bullet found (CV-LEARNINGS section 2)")
    return errs, text


# ----------------------------------------------------------------------------- chrome
def chrome(args):
    return subprocess.run([CHROME, "--headless", "--disable-gpu", "--virtual-time-budget=8000", *args],
                          capture_output=True, text=True, timeout=120)


def measure(src_dir, page):
    tmp = os.path.join(src_dir, "_measure.html")
    open(tmp, "w", encoding="utf-8").write(page.replace("</body>", BC.MEASURE))
    try:
        r = chrome(["--window-size=794,1123", "--dump-dom", "file://" + tmp])
    finally:
        os.remove(tmp)
    m = re.search(r"<title>(p1 .*?)</title>", r.stdout, re.S)
    if not m:
        sys.exit("measurement failed: no fit title from Chrome. stderr: " + r.stderr[-400:])
    nums = re.findall(r"free=(-?[\d.]+)mm lonely=(\d+)", m.group(1))
    return [float(a) for a, _ in nums], [int(b) for _, b in nums], m.group(1)


def render_pdf(src, pdf):
    chrome(["--no-pdf-header-footer", f"--print-to-pdf={pdf}", "file://" + src])
    return len(re.findall(rb"/Type\s*/Page[^s]", open(pdf, "rb").read()))


# ----------------------------------------------------------------------------- fitting
def reducible(M, page_no):
    """Yield (score, kind, container_list, bullet, role_min) for units on the overflowing page."""
    out = []
    if page_no == 1:
        for rid in PAGE1_ROLES:
            E = M["exp"][rid]
            out += [(b, E["bullets"], E["min"], rid) for b in E["bullets"]]
    else:
        for rid in PAGE2_ROLES:
            E = M["exp"][rid]
            out += [(b, E["bullets"], E["min"], rid) for b in E["bullets"]]
        for p in M["projects"]:
            out += [(b, p["bullets"], 1, "project " + p["id"]) for b in p["bullets"]]
    return out


def reduce_once(M, page_no, log):
    units = sorted(reducible(M, page_no), key=lambda u: u[0].score)
    # 1) lowest priority first: shorten if a short variant is left, else drop it
    for b, lst, mn, where in units:
        if b.can_shorten():
            b.level += 1
            log.append(("shortened", b.id, where))
            return True
        if not b.must and len(lst) > mn:
            lst.remove(b)
            log.append(("dropped", b.id, where))
            return True
    # 2) page 2 only: optional projects, then optional capability rows (last first)
    if page_no == 2:
        for p in reversed(M["projects"]):
            if p["optional"]:
                M["projects"].remove(p)
                log.append(("dropped project", p["id"], "page 2"))
                return True
        for c in reversed(M["caps"]):
            if c["optional"]:
                M["caps"].remove(c)
                log.append(("dropped capability row", c["label"], "page 2"))
                return True
    # 3) last resort: shorten or drop must bullets
    for b, lst, mn, where in units:
        if b.must and len(lst) > mn:
            lst.remove(b)
            log.append(("dropped MUST", b.id, where))
            return True
    return False


# ----------------------------------------------------------------------------- questions / coverage
def questions(master, ra, M, limit=15):
    an = ra.get("analysis", {}) or {}
    tw = an.get("tag_weights", {}) or {}
    kws = an.get("ats_keywords", []) or []
    thr = 4
    qs = []
    for i, f in master.items.items():
        if f["status"] not in ("linkedin", "unconfirmed"):
            continue
        sc, rel = score(f, tw, kws)
        if rel < thr or "text" not in f and "cv" not in f:
            continue
        qs.append((rel, sc, i, f))
    qs.sort(key=lambda x: (-x[0], -x[1]))
    return qs[:limit]


def write_report(path, ra, M, notes, fit_hist, final, lint_errs, drops, qs, text, master):
    L = []
    role = ra["role"]
    L.append(f"# Generation report: {role['company']} / {role['title']}")
    L.append(f"Generated {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} by generate_cv.py. Master: {master.path}\n")
    L.append("## Fit")
    p1, p2 = final["free"]
    L.append(f"- pages: {final['pages']}   page 1 free: {p1:.1f} mm   page 2 free: {p2:.1f} mm   "
             f"lonely lines: {final['lonely']}   (requirement: both >= {final['min']} mm, never negative)")
    L.append(f"- result: {'OK' if final['ok'] else 'FAILED, needs manual changes (see below)'}")
    L.append(f"- iterations: {len(fit_hist)}; " + "; ".join(h for h in fit_hist[-1:]))
    L.append("\n## Chosen facts")
    L.append(f"- stats: {', '.join(i for _, _, i in M['stats'])}")
    L.append(f"- profile: {', '.join(M['profile_ids'])}")
    L.append(f"- gap row: {M['gap']['id']}")
    for rid, E in M["exp"].items():
        L.append(f"- {rid}: " + ", ".join(f"{b.id}{'*' if b.level else ''}{'[pin]' if b.pinned else ''}" for b in E["bullets"]))
    for p in M["projects"]:
        L.append(f"- project {p['id']}: " + ", ".join(b.id for b in p["bullets"]))
    for c in M["caps"]:
        L.append(f"- capability row '{c['label']}': {len(c['items'])} items")
    L.append("(* = shorter variant, [pin] = pinned by the role analysis)")
    L.append("\n## Dropped or shortened by the fitter")
    L.extend([f"- {k}: {i} ({w})" for k, i, w in drops] or ["- nothing, it fitted first time"])
    L.append("\n## Skipped (not confirmed or blocked)")
    for lab, i, st, t in notes["blocked_pins"]:
        L.append(f"- pinned {i} in {lab} is `{st}`, not used: {str(t)[:110]}")
    for lab, i, st, t in notes["skipped_caps"]:
        L.append(f"- capability '{lab}': {i} is `{st}`, skipped ({t})")
    if not notes["blocked_pins"] and not notes["skipped_caps"]:
        L.append("- none")
    L.append("\n## Questions for the candidate (useful for this role, but only linkedin/unconfirmed; NOT on the CV)")
    if qs:
        for rel, sc, i, f in qs:
            t = f.get("text") or f.get("cv")
            note = f" Note: {f['note']}" if f.get("note") else ""
            L.append(f"- [{f['status']}] {i}: {t} (source: {f.get('source', '?')}){note}")
    else:
        L.append("- none")
    an = ra.get("analysis", {}) or {}
    for q in next((v for k, v in an.items() if k.startswith("questions_for_") and v), []):   # questions_for_candidate (older files: another name)
        L.append(f"- (analyst) {q}")
    L.append("\n## Lint")
    L.extend([f"- ERROR {x}" for x in lint_errs] or ["- no em dashes, no banned patterns, no never_claim_terms hits"])
    L.extend([f"- warning {w}" for w in notes["warnings"]])
    kws = an.get("ats_keywords", []) or []
    if kws:
        low = text.lower()
        have = [k for k in kws if k.lower() in low]
        miss = [k for k in kws if k.lower() not in low]
        L.append(f"\n## ATS keywords: {len(have)}/{len(kws)} present")
        L.append("- missing: " + (", ".join(miss) or "none"))
    reqs = an.get("requirements", []) or []
    if reqs:
        chosen = {b.id for E in M["exp"].values() for b in E["bullets"]} | {b.id for p in M["projects"] for b in p["bullets"]}
        L.append("\n## Requirements vs chosen facts")
        for r in reqs:
            ef = r.get("evidence_facts", []) or []
            hit = [i for i in ef if i in chosen]
            flag = "on CV" if hit else ("no evidence fact on CV" if ef else "no evidence_facts listed")
            L.append(f"- {r['id']} [{r.get('priority', '?')}/{r.get('status', '?')}] {r['text']}: {flag} {hit if hit else ''}")
    gaps = an.get("gaps", []) or []
    if gaps:
        L.append("\n## Known gaps (never claimed)")
        for g in gaps:
            L.append(f"- {g['text']} ({g.get('severity', '?')}). Honest framing: {g.get('honest_framing', '-')}")
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")
    return "\n".join(L)


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("--out")
    ap.add_argument("--master", default=DEFAULT_MASTER)
    ap.add_argument("--no-pdf", action="store_true")
    a = ap.parse_args()

    master = Master(a.master)
    ra = yaml.safe_load(open(a.analysis, encoding="utf-8"))
    notes = {"blocked_pins": [], "skipped_caps": [], "warnings": []}
    M = build_model(master, ra, notes)
    fitcfg = ra.get("fit", {}) or {}
    need = float(fitcfg.get("min_free_mm", 3))
    max_it = int(fitcfg.get("max_iterations", 30))

    out = os.path.expanduser(a.out or ra["role"]["folder"])
    src_dir = os.path.join(out, "source")
    os.makedirs(os.path.join(src_dir, "history"), exist_ok=True)
    src = os.path.join(src_dir, "cv.html")
    pdf = os.path.join(out, f"CV {ra['role']['role_name']} - {master.d['person']['name']}.pdf")

    # history: keep every previous version (named after its modification time, like build_cvs.py)
    hist = os.path.join(src_dir, "history")
    def keep(path, ext):
        if os.path.exists(path):
            name = datetime.datetime.fromtimestamp(os.path.getmtime(path)).strftime("cv-%Y%m%d-%H%M%S") + ext
            dest = os.path.join(hist, name)
            if not os.path.exists(dest):
                shutil.copy2(path, dest)
    keep(src, ".html")
    keep(pdf, ".pdf")
    if os.path.exists(PHOTO):   # optional: without it the photo circle stays empty
        shutil.copy2(PHOTO, os.path.join(src_dir, "photo1.jpeg"))

    drops, fit_hist = [], []
    final = {"ok": False, "free": [0, 0], "pages": 0, "lonely": [0, 0], "min": need}
    lint_errs, text = [], ""
    for it in range(max_it):
        page = render_html(master, M)
        lint_errs, text = lint(master, ra, page)
        if lint_errs:
            print("LINT ERRORS, nothing rendered:")
            for x in lint_errs:
                print("  -", x)
            final["free"] = [0, 0]
            write_report(os.path.join(out, "generation-report.md"), ra, M, notes, fit_hist or ["lint failed"], final, lint_errs, drops, [], text, master)
            sys.exit(2)
        open(src, "w", encoding="utf-8").write(page)
        free, lonely, raw = measure(src_dir, page)
        fit_hist.append(raw)
        final.update(free=free, lonely=lonely)
        bad = [i + 1 for i, f in enumerate(free) if f < need]
        if not bad:
            final["ok"] = True
            break
        if not reduce_once(M, bad[0], drops):
            break
    pages = 0
    if not a.no_pdf:
        pages = render_pdf(src, pdf)
    final["pages"] = pages if pages else "n/a"
    if pages and pages != 2:
        final["ok"] = False
    qs = questions(master, ra, M)
    rep = write_report(os.path.join(out, "generation-report.md"), ra, M, notes, fit_hist, final, lint_errs, drops, qs, text, master)
    print(rep)
    print(f"\nHTML: {src}\nPDF:  {pdf}\nReport: {os.path.join(out, 'generation-report.md')}")
    sys.exit(0 if final["ok"] else 1)


if __name__ == "__main__":
    main()
