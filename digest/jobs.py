#!/usr/bin/env python3
# Run with .venv/bin/python (Python 3.12 + python-jobspy for Indeed); other sources are stdlib only.
"""Daily job digest. Zero AI tokens for fetching and filtering.

Fetches public job feeds, keeps roles that match your settings and profile.md, drops jobs
already seen, scores them with keyword rules, optionally lets Claude Haiku
grade the top few (one small `claude -p` call), writes reports/<date>.html
and opens it. Run by launchd at 08:00, at login and hourly, at most once a day and never before 08:00 local.

  python3 jobs.py            normal daily run (skips if it already ran today)
  python3 jobs.py --force    run again today
  python3 jobs.py --no-ai    rule scores only, no Claude call
  python3 jobs.py --no-open  do not open the report
  python3 jobs.py --dry-run  no Claude call, does not mark jobs seen, no report; prints the new jobs and opens
                             a live progress page (reports/status-dry-run.html)
  python3 jobs.py --from-cache [date]  rebuild reports from cache/<date>.json (default today): NO source fetches, seen-state and done flag untouched,
                             writes reports/<date>[-relocation]-cache.html; add --regrade to re-run Haiku + Sonnet verify on the cached jobs
                             (posting text cached in cache/postings/<id>.txt and reused); --no-open skips the browser. Every live run saves its
                             fetched + filtered + graded jobs to cache/<date>.json.
  python3 jobs.py --add chrome  fetch a source now (here pracuj+theprotocol via Claude in Chrome) and merge its new jobs
                             into today's reports (needs today's daily run)
  python3 jobs.py --only a,b run only these sources (names as in the status line, e.g. swissdevjobs,watch:<Company>)
"""
import datetime as dt, html, http.client, json, os, re, socket, subprocess, sys, threading, time, traceback
import urllib.parse, urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))   # code
sys.path.insert(0, os.path.dirname(HERE))
from jobkit import S, path as _path   # personal settings: personal/jobkit_settings.py (never committed)
DATA = _path("DIGEST_DATA")           # state.json, cache/, reports/, profile.md, last-run.txt, .claude-token
STATE = os.path.join(DATA, "state.json")
REPORTS = os.path.join(DATA, "reports")
PROFILE = os.path.join(DATA, "profile.md")
LAST_RUN = os.path.join(DATA, "last-run.txt")
UA = "Mozilla/5.0 (compatible; personal-job-digest/1.0)"
NOW = dt.datetime.now(dt.timezone.utc)
EARLIEST_HOUR = 8  # scheduled/login runs never start before 08:00 machine-local time

# ---------------------------------------------------------------- matching
TITLE_OK, TITLE_BAD, REMOTE_OK, CITIZEN_BAD, REMOTE_BAD_ONLY = S.TITLE_OK, S.TITLE_BAD, S.REMOTE_OK, S.CITIZEN_BAD, S.REMOTE_BAD_ONLY
KEYWORDS = S.KEYWORDS   # weight: matched in title + tags + location


def score(job):
    text = " " + " ".join([job["title"], job.get("tags", ""), job.get("where", "")]).lower() + " "
    s = 0
    for w, words in KEYWORDS.items():
        s += w * sum(1 for k in words if k in text)
    if S.HOME_BONUS_RX.search(text): s += 3
    if job.get("salary"): s += 1
    return s


# ---------------------------------------------------------------- http
TOKEN_FILE = os.path.join(DATA, ".claude-token")   # optional: output of `claude setup-token`, for unattended runs
if os.path.exists(TOKEN_FILE) and not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
    os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = open(TOKEN_FILE).read().strip()


def get(url, data=None, headers=None, timeout=30):
    h = {"User-Agent": UA, "Accept": "application/json, text/html, application/xml;q=0.9, */*;q=0.8"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    for attempt in range(3):   # truncated body (IncompleteRead) / dropped connection: try again
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except (http.client.IncompleteRead, ConnectionResetError, http.client.RemoteDisconnected):
            if attempt == 2: raise
            time.sleep(3 * (attempt + 1))


def jget(url, **kw):
    return json.loads(get(url, **kw))


def ts(v):
    """Parse many date formats to aware UTC datetime (None if unknown)."""
    if v in (None, ""): return None
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            v = float(v); v = v / 1000 if v > 1e11 else v
            return dt.datetime.fromtimestamp(v, dt.timezone.utc)
        s = str(v).strip().replace("Z", "+00:00")
        try:
            d = dt.datetime.fromisoformat(s)
        except ValueError:
            from email.utils import parsedate_to_datetime
            d = parsedate_to_datetime(s)
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except Exception:
        return None


def job(source, id, title, company, where, url, posted=None, salary="", tags="", mode=""):
    return {"source": source, "id": f"{source}:{id}", "title": (title or "").strip(), "company": (company or "").strip(),
            "where": (where or "").strip(), "mode": mode, "url": url, "posted": posted.isoformat() if posted else "",
            "salary": salary or "", "tags": tags or ""}


def money(lo, hi, cur, unit="", kind=""):
    if not lo and not hi: return ""
    f = lambda x: f"{float(x):,.0f}".replace(",", " ") if x else "?"
    return f"{f(lo)}–{f(hi)} {cur or ''} {('/' + unit.lower()) if unit else ''} {kind or ''}".strip()


# ---------------------------------------------------------------- sources
def src_justjoin(since):
    out, cursor = [], 0
    for page in range(15):
        PROG.tick("justjoin", page, 15, f"page {page + 1} (100 newest offers per page, stops at the last run's date); {len(out)} senior offers so far")
        d = jget(f"https://justjoin.it/api/candidate-api/offers?from={cursor}&itemsCount=100&sortBy=newest&orderBy=descending")
        rows = d.get("data", [])
        for x in rows:
            p = ts(x.get("publishedAt"))
            if x.get("experienceLevel") not in ("senior", "manager", "c_level"): continue
            sal = ""
            for e in x.get("employmentTypes", []):
                if e.get("currencySource") == "original" and (e.get("from") or e.get("to")):
                    sal = money(e.get("fromPerUnit") or e.get("from"), e.get("toPerUnit") or e.get("to"), e.get("currency"), e.get("unit"), e.get("type")); break
            out.append(job("justjoin", x["slug"], x["title"], x.get("companyName"), x.get("city"),
                           f"https://justjoin.it/job-offer/{x['slug']}", p, sal,
                           ",".join((s.get("name", "") if isinstance(s, dict) else str(s)) for s in (x.get("requiredSkills") or [])), x.get("workplaceType", "")))
        if not rows or (ts(rows[-1].get("publishedAt")) or NOW) < since: break
        cursor = (d.get("meta", {}).get("next") or {}).get("cursor")
        if cursor is None: break
    return out


def src_nofluff(since):
    PROG.tick("nofluffjobs", detail="downloading the full Polish posting list (one large request, up to 90 s)")
    d = jget("https://nofluffjobs.com/api/posting?region=pl", timeout=90)
    PROG.tick("nofluffjobs", detail=f"downloaded {len(d.get('postings', []))} postings, filtering")
    out = []
    for x in d.get("postings", []):
        if not set(x.get("seniority") or []) & {"Senior", "Expert"}: continue
        loc = x.get("location", {})
        cities = ", ".join(sorted({p.get("city", "") for p in loc.get("places", []) if p.get("city")}))[:80]
        s = x.get("salary") or {}
        sal = money(s.get("from"), s.get("to"), s.get("currency"), s.get("period"), s.get("type"))
        tags = ",".join(t.get("value", "") for t in (x.get("tiles") or {}).get("values", []))
        mode = "remote" if x.get("fullyRemote") else loc.get("type", "")
        out.append(job("nofluffjobs", x["id"], x["title"], x.get("name"), cities,
                       f"https://nofluffjobs.com/pl/job/{x['url']}", ts(x.get("posted")), sal,
                       f"{x.get('technology', '')},{tags}", mode))
    return out


def src_bulldog(since):
    out = []
    for path in S.BULLDOG_PATHS:
        h = get(f"https://bulldogjob.pl/companies/jobs/{path}")
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
        for x in json.loads(m.group(1))["props"]["pageProps"].get("jobs", []):
            if x.get("experienceLevel") not in ("senior", "lead", "expert", "manager"): continue
            sal = x.get("denominatedSalaryLong") or {}
            m2 = sal.get("money")
            out.append(job("bulldogjob", x["id"], x.get("position"), (x.get("company") or {}).get("name"),
                           x.get("city"), f"https://bulldogjob.pl/companies/jobs/{x['id']}", None,
                           f"{m2} {sal.get('currency', '')}".strip() if m2 else "",
                           ",".join(x.get("technologyTags") or []), "remote" if x.get("remote") else ""))
    return out




LI_QUERIES = S.LI_QUERIES
LANG_DROPS = []
COUNTRY_DROPS = []
EXCLUDED_COUNTRY_RX = S.EXCLUDED_COUNTRY_RX   # hard exclusion: never shown (on-site, hybrid or remote limited to it)
LI_HUB_QUERIES = S.LI_HUB_QUERIES             # these queries also search the relocation hubs


LI_SHORT = {}


def src_linkedin(since):
    hours = max(24, int((NOW - since).total_seconds() // 3600) + 1)
    places = S.LI_PLACES   # (query part, mode); the first two are read 3 pages deep
    hubs = [(f"location={urllib.parse.quote(h)}", "") for h in S.LI_RELOCATION_HUBS]
    out = []
    n_req = n_bad = 0; last_err = None
    plan = lambda q: [(pm, st) for pm in places + (hubs if q in LI_HUB_QUERIES else []) for st in ((0, 25, 50) if pm in places[:2] else (0,))]
    total, step = sum(len(plan(q)) for q in LI_QUERIES), 0
    for q in LI_QUERIES:
        for (place, mode), start in [(pm, st) for pm in places + (hubs if q in LI_HUB_QUERIES else [])
                                     for st in ((0, 25, 50) if pm in places[:2] else (0,))]:
            # 9 Dec 2026: the first two places read 3 pages (75) per query; page 1 alone missed most LinkedIn alert jobs
            step += 1
            where = "remote" if "f_WT=2" in place else urllib.parse.unquote(place.split("=", 1)[-1].split("&")[0])[:28]
            PROG.tick("linkedin", step, total, f"'{q}' · {where} · page {start // 25 + 1} · {len(out)} jobs, {n_bad} failed requests")
            if start and LI_SHORT.get((q, place)): continue
            url = (f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?"
                   f"keywords={urllib.parse.quote(q)}&{place}&f_TPR=r{hours * 3600}&f_E=4%2C5%2C6&start={start}")
            h = None
            for attempt in range(2):   # one retry per request; skip the request (and count it) if it still fails
                try:
                    h = get(url, timeout=25); break
                except Exception as e:
                    last_err = e
                    PROG.tick("linkedin", detail=f"'{q}': {'rate-limited (429), waiting 8 s' if '429' in str(e) else type(e).__name__ + ', retrying in 3 s'}")
                    time.sleep(8 if "429" in str(e) else 3)
            n_req += 1
            if h is None:
                n_bad += 1; continue
            if len(h.split("<li>")) - 1 < 20: LI_SHORT[(q, place)] = True   # last page: skip deeper pages
            for li in h.split("<li>")[1:]:
                link = re.search(r'href="(https://[a-z]+\.linkedin\.com/jobs/view/[^"?]+)', li)
                if not link: continue
                parts = [html.unescape(s.strip()) for s in re.sub(r"<[^>]+>", "|", li).split("|") if s.strip()]
                when = re.search(r'datetime="([^"]+)"', li)
                jid = re.search(r"(\d{8,})", link.group(1))
                loc = re.search(r'job-search-card__location">\s*([^<]+)', li)
                comp = re.search(r'base-search-card__subtitle">.*?>\s*([^<]+?)\s*<', li, re.S)
                out.append(job("linkedin", jid.group(1) if jid else link.group(1), parts[0] if parts else "",
                               comp.group(1) if comp else (parts[2] if len(parts) > 2 else ""),
                               loc.group(1).strip() if loc else "", link.group(1).replace("pl.linkedin", "www.linkedin"),
                               ts(when.group(1)) if when else None, "", q, mode))
            time.sleep(1.5)
    if n_bad * 4 > n_req:   # more than a quarter of the searches failed: the source counts as failed
        raise RuntimeError(f"{n_bad}/{n_req} searches failed: {type(last_err).__name__}")
    return out


def remote_ok(where):
    w = (where or "").strip()
    if not w: return True
    parts = [p.strip() for p in re.split(r"[,/;|]| or ", w) if p.strip()]
    if any(REMOTE_OK.search(p) for p in parts): return True
    return False  # a specific country list without Poland/EU/worldwide


def src_remotive(since):
    out = []
    for cat in ["software-dev", "devops", "data", "product", "all-others"]:
        for x in jget(f"https://remotive.com/api/remote-jobs?category={cat}&limit=300").get("jobs", []):
            out.append(job("remotive", x["id"], x["title"], x.get("company_name"), x.get("candidate_required_location"),
                           x["url"], ts(x.get("publication_date")), x.get("salary", ""),
                           ",".join(x.get("tags") or []), "remote"))
    return out


def src_himalayas(since):
    out = []
    for off in range(0, 1000, 100):
        rows = jget(f"https://himalayas.app/jobs/api?limit=100&offset={off}").get("jobs", [])
        for x in rows:
            locs = ", ".join(x.get("locationRestrictions") or []) or "Worldwide"
            sal = money(x.get("minSalary"), x.get("maxSalary"), x.get("currency"), x.get("salaryPeriod"))
            out.append(job("himalayas", x.get("guid"), x["title"], x.get("companyName"), locs, x.get("applicationLink") or x.get("guid"),
                           ts(x.get("pubDate")), sal, ",".join((x.get("categories") or [])[:8]) + "," + ",".join(x.get("seniority") or []), "remote"))
        if not rows or (ts(rows[-1].get("pubDate")) or NOW) < since: break
    return out


def src_remoteok(since):
    out = []
    for x in jget("https://remoteok.com/api")[1:]:
        out.append(job("remoteok", x.get("id"), x.get("position"), x.get("company"), x.get("location"), x.get("url"),
                       ts(x.get("epoch")), money(x.get("salary_min"), x.get("salary_max"), "USD", "year"),
                       ",".join(x.get("tags") or []), "remote"))
    return out


def rss(source, url, mode="remote"):
    root = ET.fromstring(get(url).encode())
    out = []
    for it in root.iter("item"):
        g = lambda t: (it.findtext(t) or "").strip()
        title = g("title")
        company, where = "", g("region") or g("{https://weworkremotely.com}region")
        if source == "weworkremotely" and ":" in title:
            company, title = [s.strip() for s in title.split(":", 1)]
        out.append(job(source, g("guid") or g("link"), html.unescape(title), company, where, g("link"),
                       ts(g("pubDate")), "", g("category"), mode))
    return out


def src_wwr(since):
    out = []
    for c in ["remote-programming-jobs", "remote-full-stack-programming-jobs", "remote-back-end-programming-jobs",
              "remote-devops-sysadmin-jobs", "remote-management-and-finance-jobs"]:
        out += rss("weworkremotely", f"https://weworkremotely.com/categories/{c}.rss")
    return out


def src_jobicy(since):
    out = []
    for tag in ["engineering-manager", "architect", "typescript", "node", "fintech", "lead"]:
        for x in jget(f"https://jobicy.com/api/v2/remote-jobs?count=50&tag={tag}").get("jobs", []):
            out.append(job("jobicy", x["id"], html.unescape(x.get("jobTitle", "")), x.get("companyName"), x.get("jobGeo"),
                           x.get("url"), ts(x.get("pubDate")),
                           money(x.get("salaryMin"), x.get("salaryMax"), x.get("salaryCurrency"), x.get("salaryPeriod")),
                           ",".join(x.get("jobIndustry") or []) + "," + (x.get("jobLevel") or ""), "remote"))
    return out


def src_workingnomads(since):
    return [job("workingnomads", x.get("url"), x.get("title"), x.get("company_name"), x.get("location"), x.get("url"),
                ts(x.get("pub_date")), "", x.get("tags", ""), "remote")
            for x in jget("https://www.workingnomads.com/api/exposed_jobs/")]


def src_arbeitnow(since):
    out = []
    for page in (1, 2, 3):
        for x in jget(f"https://www.arbeitnow.com/api/job-board-api?page={page}").get("data", []):
            if not x.get("remote"): continue
            out.append(job("arbeitnow", x["slug"], x["title"], x.get("company_name"), x.get("location"), x["url"],
                           ts(x.get("created_at")), "", ",".join(x.get("tags") or []), "remote"))
    return out


def src_euremote(since):
    return rss("euremotejobs", "https://euremotejobs.com/feed/")


def src_cryptojobs(since):
    return rss("cryptocurrencyjobs", "https://cryptocurrencyjobs.co/index.xml", "")


def src_indeed(since):
    """Indeed Poland through JobSpy (its own Glassdoor/Google modules return nothing for Poland)."""
    from jobspy import scrape_jobs
    out = []
    total, step = len(S.INDEED_QUERIES) * len(S.INDEED_LOCATIONS), 0
    for q in S.INDEED_QUERIES:
        for loc in S.INDEED_LOCATIONS:
            PROG.tick("indeed", step, total, f"'{q}' · {loc or 'whole country'} · {len(out)} jobs"); step += 1
            kw = dict(site_name=["indeed"], search_term=q, country_indeed=S.INDEED_COUNTRY, results_wanted=25, verbose=0)
            if loc: kw["location"] = loc
            df = scrape_jobs(**kw)
            for x in df.to_dict("records"):
                d = x.get("date_posted")
                posted = ts(str(d)) if d is not None and str(d) not in ("NaT", "nan", "None") else None
                lo, hi = x.get("min_amount"), x.get("max_amount")
                sal = money(lo, hi, x.get("currency"), x.get("interval")) if lo == lo and lo else ""
                out.append(job("indeed", x.get("id") or x.get("job_url"), x.get("title"), x.get("company"),
                               x.get("location"), x.get("job_url_direct") or x.get("job_url"), posted, sal,
                               q, "remote" if x.get("is_remote") else ""))
    return out


WF_ROLES = S.WELLFOUND_ROLES
EU_OK = re.compile(r"poland|polska|europe|\beu\b|emea|worldwide|anywhere", re.I)


def src_wellfound(since):
    """Wellfound public role pages carry the listings (with accepted remote countries) in their page data."""
    out = []
    for ri, role in enumerate(WF_ROLES):
        PROG.tick("wellfound", ri, len(WF_ROLES), role)
        for path in (f"role/r/{role}", f"role/l/{role}/poland"):
            try:
                h = get(f"https://wellfound.com/{path}")
            except Exception:
                continue
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
            if not m: continue
            st = json.loads(m.group(1))["props"]["pageProps"].get("apolloState", {})
            st = st.get("data", st)
            company = {}
            for v in st.values():
                if isinstance(v, dict) and v.get("__typename") == "StartupResult":
                    for ref in json.dumps(v.get("highlightedJobListings") or []).split('"__ref": "')[1:]:
                        company[ref.split('"')[0]] = v.get("name", "")
            for k, v in st.items():
                if not (isinstance(v, dict) and v.get("__typename") == "JobListingSearchResult"): continue
                accepted = v.get("acceptedRemoteLocationNames") or []
                locs = v.get("locationNames") or []
                if v.get("remote"):
                    if accepted and not any(EU_OK.search(a) for a in accepted): continue
                    where = "Remote · accepts: " + ", ".join(accepted[:6]) if accepted else "Remote · location not verified"
                    mode, verified = "remote", (True if accepted else None)
                else:
                    if not any(S.HOME_ONSITE_RX.search(l) for l in locs): continue
                    where, mode, verified = ", ".join(locs[:3]), "onsite/hybrid", True
                j = job("wellfound", v["id"], v.get("title"), company.get(k, ""), where,
                        f"https://wellfound.com/jobs/{v['id']}-{v.get('slug', '')}", ts(v.get("liveStartAt")),
                        v.get("compensation") or "", v.get("primaryRoleTitle", ""), mode)
                j["verified"] = verified
                out.append(j)
            time.sleep(1)
    return out


# ---------------------------------------------------------------- location check on the employer's own job board
US_ONLY = re.compile(r"^(remote\s*[-–,]?\s*)?(usa|us|united states|u\.s\.|canada|us\s*/\s*canada|north america|"
                     r"[a-z .]+,\s*(ca|ny|tx|wa|ma|il|co|ga|fl|nj|pa|or|va|nc|az|mn|ut|md|on|bc)|new york|san francisco|toronto)"
                     r"(\s*[-–(].*)?$", re.I)
_ats_cache = {}


def ats_location(company, title):
    """Look the job up on the company's public Greenhouse / Lever / Ashby board. Returns its location or None."""
    base = re.sub(r"[^a-z0-9]", "", (company or "").lower())
    if not base: return None
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    t = norm(title)
    for slug in {base, re.sub(r"(inc|ltd|llc|gmbh|corp|technologies|labs|health|hq)$", "", base)}:
        if slug not in _ats_cache:
            jobs = []
            for url, pick in [(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", lambda d: [(x["title"], x["location"]["name"]) for x in d["jobs"]]),
                              (f"https://api.lever.co/v0/postings/{slug}?mode=json", lambda d: [(x["text"], (x.get("categories") or {}).get("location", "") + " " + ",".join((x.get("categories") or {}).get("allLocations") or [])) for x in d]),
                              (f"https://api.ashbyhq.com/posting-api/job-board/{slug}", lambda d: [(x["title"], x.get("location", "") + " " + ",".join(s.get("location", "") for s in x.get("secondaryLocations") or [])) for x in d["jobs"]])]:
                try:
                    jobs += pick(jget(url, timeout=15))
                except Exception:
                    pass
            _ats_cache[slug] = jobs
        hits = [loc for tt, loc in _ats_cache[slug] if norm(tt) == t] or [loc for tt, loc in _ats_cache[slug] if t and (t in norm(tt) or norm(tt) in t)]
        if hits:
            return " | ".join(sorted(set(h.strip() for h in hits)))
    return None


def verify_remote(j):
    """True = employer confirms Poland/EU/worldwide, False = employer says elsewhere only, None = could not check."""
    if j.get("verified") is not None:
        return j["verified"]
    loc = ats_location(j["company"], j["title"])
    if loc is None:
        return None
    parts = [x.strip() for x in re.split(r"[|;]", loc) if x.strip()]
    if any(EU_OK.search(x) or re.search(r"krak|warsaw|warszawa|gda|wroc", x, re.I) for x in parts):
        j["where"] = f"Remote · company site: {loc[:60]}"
        return True
    if all(US_ONLY.match(x) or re.search(r"united states|\busa?\b|canada|new york|san francisco|seattle|toronto|"
                                         r"austin|boston|chicago|,\s*(ca|ny|wa|tx|ma|il|co)\b", x, re.I) for x in parts):
        return False
    j["where"] = f"company site: {loc[:60]}"
    return None


# ---------------------------------------------------------------- pracuj.pl / theprotocol.it through your own Chrome
# Both sit behind Cloudflare for scripts. Claude in Chrome loads them in your normal browser (no bypass) and a fixed
# snippet extracts only matching senior roles, so the Haiku call stays small. Needs Chrome open with the extension.
CHROME_TITLE_RX = S.CHROME_TITLE_RX
JS_PRACUJ = ("(()=>{const rx=new RegExp('%s','i');const d=JSON.parse(document.getElementById('__NEXT_DATA__').textContent);"
             "const o=[];(function w(x){if(!x||typeof x!=='object')return;if(x.jobTitle&&x.companyName){if(rx.test(x.jobTitle)){const f=(x.offers||[])[0]||{};"
             "o.push([x.jobTitle.slice(0,70),x.companyName.slice(0,40),(f.displayWorkplace||'').slice(0,25),(x.salaryDisplayText||'').slice(0,40),(x.lastPublicated||'').slice(0,10),(x.workModes||[]).join('/').slice(0,30),"
             "(f.offerAbsoluteUri||'').split('?')[0]]);}return;}for(const k in x)w(x[k]);})(d);return 'ROWS'+JSON.stringify(o.slice(0,40));})()") % CHROME_TITLE_RX
JS_PROTOCOL = ("(()=>{const rx=new RegExp('%s','i');const d=JSON.parse(document.getElementById('__NEXT_DATA__').textContent);"
               "const o=[];(function w(x){if(!x||typeof x!=='object')return;if(x.title&&x.employer&&x.offerUrlName){if(rx.test(x.title)){"
               "const s=x.salary?JSON.stringify(x.salary).replace(/[{}\"]/g,'').slice(0,60):'';"
               "o.push([x.title.slice(0,70),x.employer.slice(0,40),(((x.workplace||[])[0]||{}).location||'').slice(0,25),s,(x.publicationDateUtc||'').slice(0,10),(x.workModes||[]).join('/').slice(0,30),"
               "'https://theprotocol.it/szczegoly/praca/'+x.offerUrlName]);}return;}for(const k in x)w(x[k]);})(d);return 'ROWS'+JSON.stringify(o.slice(0,40));})()") % CHROME_TITLE_RX

CHROME_PAGES = [(name, url, {"pracuj": JS_PRACUJ, "theprotocol": JS_PROTOCOL}[name]) for name, url in S.CHROME_PAGES]


def _chrome_tabs():
    """Return {tab_id: url} of all Chrome tabs (empty if Chrome not running)."""
    scr = ('set sep to ASCII character 9\nset out to ""\ntell application "Google Chrome"\nrepeat with w in windows\n'
           'repeat with tb in tabs of w\nset out to out & (id of tb) & sep & (URL of tb) & linefeed\nend repeat\nend repeat\nend tell\nreturn out')
    try:
        r = subprocess.run(["osascript", "-e", scr], capture_output=True, text=True, timeout=20)
        return dict(l.split("\t", 1) for l in r.stdout.splitlines() if "\t" in l)
    except Exception:
        return {}


def _close_new_job_tabs(before):
    """Close tabs opened during this run on pracuj/theprotocol (safety net if the agent forgot)."""
    for tid, url in _chrome_tabs().items():
        if tid not in before and re.search(r"pracuj\.pl|theprotocol\.it", url):
            subprocess.run(["osascript", "-e", f'tell application "Google Chrome" to repeat with w in windows\n'
                            f'close (every tab of w whose id is {tid})\nend repeat'], capture_output=True, timeout=20)


def src_chrome(since):
    _before = _chrome_tabs()
    try:
        return _src_chrome(since)
    finally:
        _close_new_job_tabs(_before)


def _src_chrome(since):
    steps = "\n".join(f"{i + 1}. Navigate the tab to {u} , wait 3 seconds, then run this exact JavaScript with javascript_tool "
                      f"and print the returned text on its own line prefixed with '{name}\\t':\n{js}"
                      for i, (name, u, js) in enumerate(CHROME_PAGES))
    prompt = ("Use Claude in Chrome only. Call tabs_context_mcp with createIfEmpty, create one new tab, then do these steps in order. "
              "Do not summarise, do not change the JavaScript, do not click anything.\n" + steps +
              "\nFinally close the tab you created. Your final answer must contain only the prefixed lines.")
    tools = ",".join("mcp__claude-in-chrome__" + t for t in ("tabs_context_mcp", "tabs_create_mcp", "navigate",
                                                          "javascript_tool", "tabs_close_mcp"))
    r = subprocess.run(["claude", "-p", "--chrome", "--model", "haiku", "--tools", "", "--allowedTools", tools,
                        "--no-session-persistence"], input=prompt, capture_output=True, text=True, timeout=420)
    out = []
    for line in r.stdout.splitlines():
        m = re.match(r"\s*(pracuj|theprotocol)\s+ROWS(\[.*)$", line)
        if not m: continue
        rows = re.findall(r'\[((?:"(?:[^"\\]|\\.)*",?\s*){7})\]', m.group(2))
        for row in rows:
            try:
                t, c, place, sal, when, modes, url = json.loads("[" + row.rstrip(", ") + "]")
            except Exception:
                continue
            mode = "remote" if re.search(r"zdaln|remote|home", modes, re.I) else ("hybrid" if re.search(r"hybryd", modes, re.I) else modes)
            out.append(job(m.group(1), url, t, c, place, url, ts(when), sal, "", mode))
    if not out and r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout)[-80:])
    return out


POSTKILO_FAMILIES = S.POSTKILO_FAMILIES
POSTKILO_EU = {"EU", "EMEA", "EUROPE", "PL", "CEE"}


def src_postkilo(since):
    """postkilo.com: the RSS feed holds only ~4 h of jobs, so read the newest 50 embedded in each
    role page instead (pages are allowed by robots.txt; /api/ and /data/ are not, so never call those).
    Each row carries a location scope: worldwide, region (EU/EMEA...), country list, us_only."""
    def un(v):
        if isinstance(v, list) and len(v) == 2 and isinstance(v[0], int):
            return [un(i) for i in v[1]] if v[0] == 1 else un(v[1])
        if isinstance(v, dict): return {k: un(x) for k, x in v.items()}
        return v
    out = []
    for i, fam in enumerate(POSTKILO_FAMILIES):
        PROG.tick("postkilo", i, len(POSTKILO_FAMILIES), fam)
        h = get(f"https://postkilo.com/{fam}/")
        m = re.search(r'props="([^"]*initialRows[^"]*)"', h)
        if not m: continue
        for r in un(json.loads(html.unescape(m.group(1)))).get("initialRows", []):
            sc, regions = r.get("sc", ""), {x.strip().upper() for x in (r.get("r") or "").split(",") if x.strip()}
            if not (sc == "worldwide" or regions & POSTKILO_EU): continue
            hit = sorted(regions & POSTKILO_EU)
            label = "Remote · worldwide" if sc == "worldwide" else f"Remote · {', '.join(hit + sorted(regions - set(hit)))[:40]}"
            j = job("postkilo", r["u"].strip("/").split("/")[-1], r.get("t"), r.get("c"), label,
                    "https://postkilo.com" + r["u"], ts(r.get("p")), "", fam, "remote")
            j["verified"] = True
            out.append(j)
        time.sleep(1)
    return out


# ---------------------------------------------------------------- company watchlist (public ATS JSON feeds, no login)
WATCHLIST = S.WATCHLIST   # name: (ats, slug); ats = lever | lever-eu | greenhouse | ashby
PL_CITY = re.compile(r"poland|polska|krak|cracow|warsaw|warszawa|wroc|gda[nń]sk|pozna[nń]|łódź|lodz|katowice", re.I)


def src_watch(name):
    ats, slug = WATCHLIST[name]
    def run(since):
        rows = []   # (id, title, location text, remote flag, url, posted)
        if ats in ("lever", "lever-eu"):
            host = "api.eu.lever.co" if ats == "lever-eu" else "api.lever.co"
            for x in jget(f"https://{host}/v0/postings/{slug}?mode=json"):
                c = x.get("categories") or {}
                loc = " | ".join([c.get("location") or ""] + (c.get("allLocations") or []))
                rows.append((x["id"], x["text"], loc, (x.get("workplaceType") or "").lower() == "remote",
                             x.get("hostedUrl"), ts(x.get("createdAt"))))
        elif ats == "greenhouse":
            for x in jget(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs").get("jobs", []):
                rows.append((x["id"], x["title"], (x.get("location") or {}).get("name", ""), False,
                             x.get("absolute_url"), ts(x.get("updated_at"))))
        elif ats == "ashby":
            for x in jget(f"https://api.ashbyhq.com/posting-api/job-board/{slug}").get("jobs", []):
                if x.get("isListed") is False: continue
                loc = " | ".join([x.get("location") or ""] + [s.get("location", "") if isinstance(s, dict) else str(s) for s in x.get("secondaryLocations") or []])
                rows.append((x["id"], x["title"], loc, bool(x.get("isRemote")) or (x.get("workplaceType") or "").lower() == "remote",
                             x.get("jobUrl") or x.get("applyUrl"), ts(x.get("publishedAt"))))
        out = []
        for jid, title, loc, remote, url, posted in rows:
            parts = [p.strip() for p in re.split(r"[|;,/()]", loc) if p.strip()]
            is_remote = remote or bool(re.search(r"remote", loc, re.I))
            if PL_CITY.search(loc):
                mode, verified = ("remote" if is_remote else "onsite/hybrid"), True
            elif is_remote and any(EU_OK.search(p) for p in parts):
                mode, verified = "remote", True
            elif is_remote and all(re.fullmatch(r"remote|remote\s*-?\s*", p, re.I) for p in parts):
                mode, verified = "remote", None   # remote with no country given
            elif not is_remote:
                mode, verified = "onsite/hybrid", True   # on-site/hybrid anywhere: relocation is fine (visa may be needed outside EU)
            else:
                continue   # remote limited to other countries (UK, US, DE only...): not eligible from Poland
            j = job(f"watch:{slug}", jid, title, name, loc[:80] if verified else "Remote · location not verified", url, posted, "", "watchlist", mode)
            j["verified"] = verified
            out.append(j)
        return out
    return run


def src_dev_board(source, host):
    """SwissDevJobs / GermanTechJobs public jobsLight JSON. Only fully-remote roles. The feed has no country
    eligibility, so they are shown as 'not verified' (a CH/DE remote role may require living there)."""
    def run(since):
        out = []
        for x in jget(f"https://{host}/api/jobsLight", timeout=90):
            if x.get("isPaused"): continue
            wp = x.get("workplace") or ""
            remote = wp == "remote"
            sal = money(x.get("annualSalaryFrom"), x.get("annualSalaryTo"), "CHF" if "swiss" in host else "EUR", "year")
            j = job(source, x["jobUrl"], x.get("name"), x.get("company"), "Remote · location not verified (CH/DE listing)" if remote else f"{'Switzerland' if 'swiss' in host else 'Germany'} · {wp or 'on-site'}",
                    f"https://{host}/jobs/{x['jobUrl']}", ts(x.get("activeFrom")), sal,
                    ",".join((x.get("technologies") or [])[:8]) + f",lang:{x.get('language') or 'English'},{x.get('expLevel', '')}", "remote" if remote else "onsite/hybrid")
            j["verified"] = None if remote else True
            out.append(j)
        return out
    return run


ECB_OK = re.compile(r"\b(it|ict|digital|technolog\w*|architect\w*|payment\w*|product|data|engineer\w*|software|cyber|security|"
                    r"delivery|project|programme|program|innovation|euro|dlt|blockchain|ai|automation|solution\w*|platform|cloud|infrastructure|target|settlement)\b", re.I)


def src_ecb(since):
    """ECB talent portal (talent.ecb.europa.eu/careers/SearchJobs, 9 Dec 2026): public HTML list, 10 per page.
    No posted date on the list (only the closing date), so seen-state alone stops repeats."""
    out, seen = [], set()
    for off in range(0, 200, 10):
        PROG.tick("ecb", off // 10, 20, f"listing page {off // 10 + 1}")
        h = get(f"https://talent.ecb.europa.eu/careers/SearchJobs/?jobRecordsPerPage=10&jobOffset={off}")
        rows = re.findall(r'href="(https://talent\.ecb\.europa\.eu/careers/JobDetail/[^"?]+/(\d+))"[^>]*>(.*?)</a>(.*?)(?=href="https://talent\.ecb\.europa\.eu/careers/JobDetail/[^"?]+/\d+"[^>]*>[^<]*\w|$)', h, re.S)
        new = 0
        for url, jid, title, rest in rows:
            title = html.unescape(re.sub(r"<[^>]+>", " ", title)).strip()
            if jid in seen or not title: continue
            seen.add(jid); new += 1
            txt = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", rest)).split())
            close = (re.search(r"\d{2}-[A-Za-z]{3}-\d{4}", txt) or [""])[0]
            j = job("ecb", jid, title, "European Central Bank", "Frankfurt am Main, Germany", url, None,
                    f"closes {close}" if close else "", "ecb,eu institution," + txt[:150], "onsite/hybrid")
            j["verified"] = True
            if ECB_OK.search(title): j["ecb_ok"] = True
            out.append(j)
        if not new: break
    return out


KPMG_CC = {"BE": "Belgium", "LU": "Luxembourg", "NL": "Netherlands", "DE": "Germany", "FR": "France", "IE": "Ireland", "PL": "Poland",
           "CY": "Cyprus", "MT": "Malta", "GR": "Greece", "PT": "Portugal", "ES": "Spain", "IT": "Italy", "AT": "Austria", "CZ": "Czechia",
           "KW": "Kuwait", "AE": "United Arab Emirates", "SA": "Saudi Arabia", "QA": "Qatar", "BH": "Bahrain", "GB": "United Kingdom"}

KPMG_QUERIES = S.KPMG_QUERIES


def src_kpmg(since):
    """KPMG Europe & Middle East careers (SuccessFactors RMK, ema-careers.kpmg.com) public RSS per keyword (9 Dec 2026).
    Includes KPMG Belgium's EU Institutions practice (Zaventem/Brussels)."""
    out, seen = [], set()
    for i, q in enumerate(KPMG_QUERIES):
        PROG.tick("kpmg", i, len(KPMG_QUERIES), f"'{q}'")
        x = get(f"https://ema-careers.kpmg.com/services/rss/job/?locale=en_US&keywords=({urllib.parse.quote(q)})")
        for it in ET.fromstring(x).findall(".//item"):
            link = (it.findtext("link") or "").split("?")[0]
            jid = (re.search(r"/(\d{6,})/", link) or [None, link])[1]
            if jid in seen: continue
            seen.add(jid)
            t = it.findtext("title") or ""
            m = re.match(r"(.*)\(([^()]*),\s*([A-Z]{2})\)\s*$", t)
            title, city, cc = (m.group(1).strip(), m.group(2).strip(), m.group(3)) if m else (t, "", "")
            desc = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", it.findtext("description") or "")).split())
            posted = None
            try: posted = dt.datetime.strptime((it.findtext("pubDate") or "")[:25].strip(), "%a, %d %b %Y %H:%M:%S").replace(tzinfo=dt.timezone.utc)
            except Exception: pass
            j = job("kpmg", jid, title, "KPMG", f"{city}, {KPMG_CC.get(cc, cc)}".strip(", "), link, posted, "",
                    ("eu institutions," if re.search(r"EU Institutions|European (Commission|institutions|Central Bank)", t + desc, re.I) else "") + desc[:400], "onsite/hybrid")
            j["verified"] = True
            if j["tags"].startswith("eu institutions") and not TITLE_BAD.search(title) and not re.search(r"junior|intern|audit", title, re.I):
                j["ecb_ok"] = True   # EU-institutions work passes the title filter, like ECB roles
            out.append(j)
        time.sleep(1)
    return out


EMAIL_LI_MSGS = []


def src_email(since):
    """Pracuj.pl + LinkedIn job-alert emails, read-only via email_alerts.sh (claude -p haiku + Gmail connector). 9 Dec 2026.
    The alert emails list jobs the scrapers miss (LinkedIn deep pages, pracuj saved searches)."""
    import subprocess, glob
    f = os.path.join(CACHE, f"email-alerts-{dt.date.today().isoformat()}.json")
    if not os.path.exists(f):
        t0 = time.time()
        proc = subprocess.Popen([os.path.join(HERE, "email_alerts.sh")])
        while proc.poll() is None and time.time() - t0 < 1200:   # heartbeat while claude -p reads the emails
            PROG.tick("email alerts", detail=f"claude -p is reading job-alert emails (Gmail, read-only): {int(time.time() - t0)} s so far, usually 1-4 min")
            time.sleep(5)
        if proc.poll() is None: proc.kill()
    if not os.path.exists(f): raise RuntimeError("email_alerts.sh produced no file")
    d = json.load(open(f))
    EMAIL_LI_MSGS[:] = d.get("li_messages", [])
    out = []
    for x in d.get("jobs", []):
        url = (x.get("url") or "").split("?")[0]
        m = re.search(r"oferta,(\d+)|/jobs/view/(\d+)", url)
        jid = (m.group(1) or m.group(2)) if m else url
        posted = None
        try: posted = dt.datetime.fromisoformat(x.get("email_date", "")).replace(tzinfo=dt.timezone.utc)
        except Exception: pass
        src = "pracuj" if x.get("src") == "pracuj" else "linkedin"
        out.append(job(src, jid, x.get("title", ""), x.get("company", ""), x.get("where", ""), url, posted, x.get("salary", ""), "email alert"))
    # Alert emails carry only a title: fetch the posting for plausible titles so grading judges fit on the real text;
    # if the posting can't be read, mark the row 'details unknown' instead of guessing (9 Dec 2026).
    cand = [j for j in out if TITLE_OK.search(j["title"]) and not TITLE_BAD.search(j["title"])]
    def enrich(j):
        txt = fetch_posting(j)
        if len(txt) >= 300:
            ms = [m.start() for m in re.finditer(r"(?i)(requirements|qualifications|must have|your profile|wymagania|oczekujemy|responsibilities|zakres obowiązków|what you.ll do)", txt)]
            j["tags"] = "email alert; " + (txt[min(ms):] if ms else txt)[:700]
        else:
            j["tags"] = "email alert; details unknown (posting could not be read)"; j["details_unknown"] = True
    done = [0]
    def enrich_counted(j):
        enrich(j); done[0] += 1
        PROG.tick("email alerts", done[0], len(cand), f"reading postings of alert jobs ({len(out)} jobs in the emails)")
    with ThreadPoolExecutor(6) as ex: list(ex.map(enrich_counted, cand))
    return out


SOURCES = {"justjoin": src_justjoin, "nofluffjobs": src_nofluff, "bulldogjob": src_bulldog, "linkedin": src_linkedin,
           "remotive": src_remotive, "himalayas": src_himalayas, "remoteok": src_remoteok, "weworkremotely": src_wwr,
           "jobicy": src_jobicy, "workingnomads": src_workingnomads, "arbeitnow": src_arbeitnow,
           "euremotejobs": src_euremote, "cryptocurrencyjobs": src_cryptojobs, "indeed": src_indeed, "wellfound": src_wellfound, "postkilo": src_postkilo, "ecb": src_ecb, "kpmg": src_kpmg, "email alerts": src_email, "pracuj+theprotocol (Chrome)": src_chrome,
           "swissdevjobs": src_dev_board("swissdevjobs", "swissdevjobs.ch"),
           "germantechjobs": src_dev_board("germantechjobs", "germantechjobs.de")}
SOURCES.update({f"watch:{n}": src_watch(n) for n in WATCHLIST})
REMOTE_SOURCES = {"remotive", "himalayas", "remoteok", "weworkremotely", "jobicy", "workingnomads", "arbeitnow",
                  "euremotejobs", "cryptocurrencyjobs"}


MANUAL_FALLBACK = S.MANUAL_FALLBACK   # sites that block scripts: one click opens the right search in your browser


# ---------------------------------------------------------------- filtering
LANGS = S.BLOCKED_LANGUAGES   # drop jobs that REQUIRE one of these; 'nice to have' stays
LANG_REQ = re.compile(
    rf"\b({LANGS})\b[^|;.]{{0,25}}\b(c1|c2|b2|fluent|fluency|native|required|must|mandatory|essential|business[- ]level|proficien\w*|speaker)\b"
    rf"|\b(fluent|native|proficient|fluency|business[- ]level)\b[^|;.]{{0,12}}\b({LANGS})\b"
    rf"|\b(deutschkenntnisse|flie(ß|ss)end\w*|verhandlungssicher\w*|franz[öo]sischkenntnisse)\b|lang:(?!english)"
    rf"|\(([mwdxgn]/){{1,2}}[mwdxgn]\)|\b(m/w/d|w/m/d|d/m/w)\b",
    re.I)
NICE = re.compile(r"nice[- ]to[- ]have|plus\b|advantage|asset|bonus|preferred|desirable", re.I)


def lang_required(j):
    t = " ".join([j["title"], j["tags"] or "", j["where"] or ""])
    m = LANG_REQ.search(t)
    if not m: return False
    ctx = t[max(0, m.start() - 40): m.end() + 40]
    return not NICE.search(ctx)


EU_RE = re.compile(
    r"poland|polska|krak|cracow|warsz|warsaw|wroc|gda|pozn|łódź|lodz|katow|germany|deutschland|berlin|munich|münchen|hamburg|frankfurt|cologne|köln|düsseldorf|stuttgart|"
    r"france|paris|lyon|spain|madrid|barcelona|portugal|lisbon|porto|italy|milan|rome|netherlands|amsterdam|rotterdam|utrecht|eindhoven|belgium|brussels|luxembourg|"
    r"ireland|dublin|austria|vienna|wien|czech|prague|praha|slovakia|bratislava|hungary|budapest|romania|bucharest|bulgaria|sofia|croatia|zagreb|slovenia|"
    r"estonia|tallinn|latvia|riga|lithuania|vilnius|finland|helsinki|sweden|stockholm|gothenburg|denmark|copenhagen|greece|athens|cyprus|malta|"
    r"\beu\b|emea|\bpl\b|\bde\b|\bnl\b", re.I)
COUNTRIES = [(re.compile(a, re.I), b, c) for a, b, c in S.COUNTRIES]   # (regex, country, visa note)


def country_of(where):
    for rx, name, visa in COUNTRIES:
        if rx.search(where or ""): return name, visa
    return "", ""


def region(j):
    """'core' = remote anywhere or on-site/hybrid in the EU (incl. Poland); 'reloc' = on-site/hybrid outside the EU."""
    w = j["where"] or ""
    if j["mode"] == "remote" or re.search(r"\bremote\b", w, re.I): return "core"
    if j["source"] in ("justjoin", "nofluffjobs", "bulldogjob") or j["source"].startswith("pracuj"): return "core"
    if country_of(w)[0]: return "reloc"
    return "core" if (EU_RE.search(w) or not w) else "reloc"


def keep(j, since):
    if not j["title"] or not j["url"]: return False
    if not (TITLE_OK.search(j["title"]) or j.get("ecb_ok")) or TITLE_BAD.search(j["title"]): return False
    p = ts(j["posted"])
    if p and p < since: return False
    if j["source"] in REMOTE_SOURCES and not remote_ok(j["where"]): return False
    # relocation anywhere is fine (6 Dec 2026); still drop explicit US-citizen / clearance roles
    if EXCLUDED_COUNTRY_RX.search(" ".join([j["title"], j["tags"] or "", j["where"] or ""])): COUNTRY_DROPS.append(j["id"]); return False
    if lang_required(j): LANG_DROPS.append(j["id"]); return False
    if CITIZEN_BAD.search(" ".join([j["title"], j["tags"] or "", j["where"] or ""])): return False
    return True


def _norm_title(s):
    s = (s or "").lower().replace("–", "-").replace("—", "-")
    s = re.sub(r"\((m|k|f|w|d|x)(/[a-z]+)+\)|\b(m|k)/(k|m|f|x)(/[a-z])?\b", " ", s)   # (k/m/x), m/f/d
    return re.sub(r"[^a-z0-9]+", "", s)


def dup_keys(j):
    """Keys shared by the same job on different portals or through an agency:
    normalised title + each company part ('Agency IT / ClientCo' -> agency it, clientco)."""
    title = _norm_title(j.get("title"))
    parts = re.split(r"\s*(?:/|\||,|\(|\)|\bvia\b|\bfor\b|\bclient:?)\s*", (j.get("company") or "").lower())
    cos = {" ".join(norm_company(x)) for x in parts if x.strip()} or {""}
    return {f"tc:{title}|{c}" for c in cos if c} or {f"tc:{title}|"}


def dedupe(jobs):
    """Merge the same role seen on several portals or via an agency (union on shared title+company keys).
    Keeps the posting with a salary (else the first) and lists the other links in j['also']."""
    groups, owner = [], {}
    for j in jobs:
        ks = dup_keys(j); hit = {owner[k] for k in ks if k in owner}
        if hit:
            g = min(hit)
            for h in sorted(hit - {g}, reverse=True):
                groups[g] += groups[h]; groups[h] = []
            groups[g].append(j)
        else:
            g = len(groups); groups.append([j])
        for x in groups[g]:
            for k in dup_keys(x): owner[k] = g
    out = []
    for g in groups:
        if not g: continue
        best = next((x for x in g if x.get("salary")), g[0])
        also, seen_u = [], {best["url"]}
        for x in g:
            if x["url"] not in seen_u:
                seen_u.add(x["url"]); also.append({"source": x.get("source", ""), "company": x.get("company", ""), "url": x["url"], "id": x["id"]})
        if also: best = dict(best, also=also)
        out.append(best)
    return out


def also_html(j, e):
    """'also on: justjoin, nofluffjobs' links for a role merged from several portals."""
    if not j.get("also"): return ""
    links = ", ".join("<a href='%s' target='_blank'>%s</a>" % (e(a["url"]), e(a["source"] or "link")) for a in j["also"])
    return "<br><small>also on: " + links + "</small>"


def mark_seen(seen, j, day):
    """Mark the job, its merged duplicates and its title+company keys as seen, so a repost elsewhere is skipped later."""
    seen[j["id"]] = day
    for a in j.get("also") or []: seen[a["id"]] = day
    for k in dup_keys(j): seen[k] = day
    for a in j.get("also") or []:
        for k in dup_keys(a | {"title": j["title"]}): seen[k] = day


def ai_grade(jobs, reloc=False):
    """One small model call: grade the shortlist A/B/C with a one-line reason."""
    profile = ""
    if os.path.exists(PROFILE):
        with open(PROFILE, encoding="utf-8") as profile_file:
            profile = profile_file.read()
    lines = "\n".join(f"{i}|{j['title']}|{j['company']}|{j['where']} {j['mode']}|{j['salary'] or '-'}|{j['tags'][:120]}"
                      for i, j in enumerate(jobs))
    prompt = (f"Candidate profile:\n{profile}\n\nJobs (index|title|company|location|salary|tags):\n{lines}\n\n"
              "Grade each job for this candidate: A strong, B good, C stretch, X not a fit (wrong level, stack or "
              "location the candidate can't do). " + S.GRADE_RELOCATION + "VISA: grade on role fit only. A visa or work-permit need must NOT lower the grade. 'why' is about skills, domain and seniority fit ONLY: NEVER mention visa, sponsorship, work permit, relocation, on-site/hybrid/remote or any country or city in 'why' (they have their own columns). ONLY exception: if the posting explicitly says no visa sponsorship, or that the candidate must already have the right to work there, grade C and write 'no sponsorship'. Use ONLY the data given: never guess facts that are not there (eligibility, "
              "visa, company plans). " + S.GRADE_EXCLUSIONS + "STRICT: A means a clear match on title, seniority AND stack with no visible gap; if the stack, domain or level is only partly shown, grade B, never A. " + S.GRADE_LANGUAGE + (
              "These are RELOCATION jobs outside the EU: judge role fit only; never mention visa, country, on-site or relocation. " if reloc else "") + "If a location says 'not verified', grade at most B and write 'location not verified'. Reply ONLY with JSON lines, one per job: "
              '{"i":0,"g":"A","why":"max 12 words: which strength it matches, any gap"}')
    provider = os.environ.get("LLM_PROVIDER", getattr(S, "LLM_PROVIDER", "claude")).lower()
    if provider == "openrouter":
        key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if not key:
            return False
        payload = json.dumps({
            "model": os.environ.get("OPENROUTER_MODEL", getattr(S, "OPENROUTER_MODEL", "anthropic/claude-haiku-4.5")),
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/chat/completions",
            data=payload,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=240) as response:
                result = json.loads(response.read().decode("utf-8"))
            output = result["choices"][0]["message"]["content"]
        except (urllib.error.URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError,
                KeyError, IndexError, TypeError):
            return False
        success = True
    elif provider == "claude":
        r = subprocess.run(["claude", "-p", "--model", "haiku", "--tools", "", "--strict-mcp-config", "--no-session-persistence"], input=prompt, capture_output=True,
                           text=True, timeout=240)
        output = r.stdout
        success = r.returncode == 0
    else:
        return False
    if not isinstance(output, str):
        return False
    applied = False
    for line in output.splitlines():
        m = re.search(r"\{.*\}", line)
        if not m: continue
        try:
            o = json.loads(m.group(0)); i = int(o["i"])
            if provider == "openrouter" and (i < 0 or i >= len(jobs) or o.get("g") not in ("A", "B", "C", "X")):
                continue
            j = jobs[i]
            j["grade"], j["why"] = o.get("g", j["grade"]), o.get("why", "")
            applied = applied or (o.get("g") in ("A", "B", "C", "X"))
        except Exception:
            pass
    return success if provider == "claude" else applied


def _clean(raw):
    raw = re.sub(r"(?is)<(script|style|nav|footer|header)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<(br|/p|/li|/h\d|/div)\s*/?>", "\n", raw)
    txt = html.unescape(re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", " ", raw)))
    return re.sub(r"\n\s*\n+", "\n", txt).strip()


CACHE = os.path.join(DATA, "cache")


def fetch_posting(j):
    pf = os.path.join(CACHE, "postings", re.sub(r"[^\w.-]+", "_", str(j.get("id") or j["url"]))[-120:] + ".txt")
    if os.path.exists(pf): return open(pf).read()
    txt = _fetch_posting(j)
    if txt:
        os.makedirs(os.path.dirname(pf), exist_ok=True); open(pf, "w").write(txt)
    return txt


def _fetch_posting(j):
    """Full posting text: LinkedIn guest API (retry on 429), JSON-LD (justjoin and others), else page text. '' on failure."""
    url, last = j["url"], None
    nf = re.search(r"nofluffjobs\.com/(?:[a-z]{2}/)?job/([^/?#]+)", url)
    if nf: return _fetch_nofluff(nf.group(1))
    m = re.search(r"linkedin\.com/jobs/view/(?:.*-)?(\d{6,})", url)
    if m: url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{m.group(1)}"
    for wait in (0, 3, 8, 15):
        time.sleep(wait)
        try:
            raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"}), timeout=15).read(600000).decode("utf-8", "ignore")
            break
        except urllib.error.HTTPError as ex:
            last = ex
            if ex.code != 429: return ""
        except Exception:
            return ""
    else:
        return ""
    mm = re.search(r'(?is)show-more-less-html__markup[^>]*>(.*?)</div>', raw) if m else None
    if mm: return _clean(mm.group(1))
    for ld in re.findall(r'(?is)<script[^>]+ld\+json[^>]*>(.*?)</script>', raw):
        try:
            d = json.loads(ld)
            for o in (d if isinstance(d, list) else d.get("@graph", [d])):
                if isinstance(o, dict) and o.get("description"): return _clean(str(o["description"]))
        except Exception:
            pass
    return _clean(raw)


def _fetch_nofluff(slug):
    """No Fluff Jobs posting API: full mandatory / nice-to-have lists, requirements and daily tasks
    (the page's JSON-LD holds only the company blurb)."""
    try:
        d = json.loads(urllib.request.urlopen(urllib.request.Request(f"https://nofluffjobs.com/api/posting/{slug}",
                       headers={"User-Agent": UA, "Accept": "application/json"}), timeout=15).read().decode("utf-8", "ignore"))
    except Exception:
        return ""
    r = d.get("requirements") or {}
    musts = ", ".join(x.get("value", "") for x in r.get("musts") or [])
    nices = ", ".join(x.get("value", "") for x in r.get("nices") or [])
    tasks = "\n".join(str(x) for x in ((d.get("specs") or {}).get("dailyTasks") or []))
    return (f"Requirements (mandatory): {musts}\n{_clean(str(r.get('description') or ''))}\n"
            f"Responsibilities:\n{tasks}\nNice to have: {nices}\n{_clean(str((d.get('details') or {}).get('description') or ''))}").strip()


# A technology the candidate will not work with (settings: EXCLUDED_TECH_*; None turns the filter off).
TECH_RX, _TECH_ALT = S.EXCLUDED_TECH_RX, S.EXCLUDED_TECH_ALT_RX
_NICE_RX = re.compile(r"(?i)nice[ -]to[ -]have|mile widziane|bonus points|would be a plus|is a plus|preferred qualifications|optional")


def tech_required(j, txt=""):
    """True when the excluded technology is required, in the title, tags or the must-have part of the
    posting. Not when it is one of several accepted languages ('Java or Node.js')."""
    def hard(s):
        for m in TECH_RX.finditer(s or ""):
            ctx = s[max(0, m.start() - 45): m.end() + 45]
            if not (_TECH_ALT.search(ctx) and re.search(r"(?i)\bor\b|/|\blub\b|either|any of|one of", ctx)): return True
        return False
    if hard(j.get("title")): return True
    if txt and len(txt) >= 300:                      # the posting text decides when we have it
        return hard(_NICE_RX.split(txt, 1)[0])
    tags = j.get("tags") or ""                       # tag list only: the tech with no accepted alternative in the list
    return bool(TECH_RX.search(tags)) and not _TECH_ALT.search(tags)


def drop_excluded_tech(core, reloc, status):
    """In place: drop roles that require the excluded tech; reads the posting (cached) for job-board and email sources whose tags are partial."""
    if TECH_RX is None: return
    def check(j):
        if TECH_RX.search(j.get("title") or "") and tech_required(j): return True
        if j["source"] in ("nofluffjobs", "justjoin", "bulldogjob") or str(j.get("tags", "")).startswith("email alert"):
            return tech_required(j, fetch_posting(j))
        return tech_required(j)
    n, total, done = 0, len(core) + len(reloc), [0]
    def counted(j):
        r = check(j); done[0] += 1
        if done[0] % 5 == 0 or done[0] == total:
            PROG.set(phase=f"checking postings for {S.EXCLUDED_TECH_NAME}: {done[0]}/{total}")
        return r
    for lst in (core, reloc):
        with ThreadPoolExecutor(6) as ex: flags = list(ex.map(counted, lst))
        n += sum(flags); lst[:] = [j for j, f in zip(lst, flags) if not f]
    if n: status[f"dropped: requires {S.EXCLUDED_TECH_NAME}"] = n


def verify_top(jobs, cap=12, grades=("A",)):
    """Second pass, A grades only: Sonnet re-grades from the requirements/responsibilities text (~4000 chars).
    Never downgrades for missing info: unfetched or thin excerpts keep the Haiku grade, marked '(unverified)'."""
    top = [j for j in sorted(jobs, key=lambda j: j.get("grade", "C")) if j.get("grade") in grades and not j.get("applied")][:cap]
    items = []
    for i, j in enumerate(top):
        txt = fetch_posting(j)
        if len(txt) < 300:
            j["why"] = (j.get("why") or "") + " (unverified)"; continue
        ms = [m.start() for m in re.finditer(r"(?i)(requirements|qualifications|must have|what you.ll need|your profile|wymagania|we expect|responsibilities|what you.ll do|about you)", txt)]
        txt = txt[min(ms):][:4000] if ms else txt[:4000]
        items.append((i, txt))
    if not items: return 0
    profile = open(PROFILE).read() if os.path.exists(PROFILE) else ""
    body = "\n\n".join(f"#{i} {top[i]['title']} | {top[i]['company']} | {top[i]['where']}\n{t}" for i, t in items)
    prompt = (f"Candidate profile:\n{profile}\n\nPosting excerpts:\n{body}\n\nRe-grade each job: A only if every must-have in the excerpt "
              "(stack, years, domain, certifications, language, location rules) is confirmed in the profile; " + S.VERIFY_EXCLUSIONS + "B if one medium gap; C if a named must-have is missing. "
              "VISA: grade on fit only; a visa/work-permit need never lowers the grade (shown in a separate column); only if the posting explicitly says no visa sponsorship or right to work required, grade C and say 'no sponsorship'. In 'why' NEVER mention visa, sponsorship, relocation, on-site/hybrid/remote or any country or city: skills, domain and seniority only. "
              "If the excerpt has no requirements or responsibilities to judge, or is cut off, return g=U (unverified): NEVER downgrade for missing information, only for a named gap. "
              'Reply ONLY with JSON lines: {"i":0,"g":"A","why":"max 12 words incl. the named gap"}')
    r = subprocess.run(["claude", "-p", "--model", "sonnet", "--tools", "", "--strict-mcp-config", "--no-session-persistence"], input=prompt,
                       capture_output=True, text=True, timeout=300)
    done = set()
    for line in r.stdout.splitlines():
        m = re.search(r"\{.*\}", line)
        if not m: continue
        try:
            o = json.loads(m.group(0)); k = int(o["i"]); j = top[k]
            if o.get("g") in ("A", "B", "C"): j["grade"], j["why"] = o["g"], "verified: " + o.get("why", ""); done.add(k)
        except Exception:
            pass
    for k, _ in items:
        if k not in done: top[k]["why"] = (top[k].get("why") or "") + " (unverified)"
    return len(done)


def rule_grade(j):
    s = j["score"]
    j["grade"] = "A" if s >= 12 else "B" if s >= 7 else "C"
    j["why"] = ""


# ---------------------------------------------------------------- CV folders
CV_ROOT = _path("CV_ROOT")
_CV_INDEX = None
_ROLE_STOP = {"and", "of", "the", "for", "at", "in", "a", "to", "m", "f", "d", "w", "senior", "sr"}


def _words(s):
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in _ROLE_STOP}


def cv_index():
    global _CV_INDEX
    if _CV_INDEX is None:
        _CV_INDEX = []
        try:
            for co in sorted(os.listdir(CV_ROOT)):
                cp = os.path.join(CV_ROOT, co)
                if co.startswith(("_", ".")) or not os.path.isdir(cp): continue
                for role in sorted(os.listdir(cp)):
                    rp = os.path.join(cp, role)
                    if not os.path.isdir(rp): continue
                    try: posting = open(os.path.join(rp, "job-posting.md"), errors="replace").read()
                    except OSError: posting = ""
                    pdfs = sorted(f for f in os.listdir(rp) if f.lower().endswith(".pdf") and f.startswith("CV"))
                    _CV_INDEX.append({"co": norm_company(co), "words": _words(role), "dir": rp, "posting": posting,
                                      "pdf": os.path.join(rp, pdfs[0]) if pdfs else None})
        except OSError:
            pass
    return _CV_INDEX


def cv_for(j):
    """CV folder for a job: its URL appears in a job-posting.md, or same company (norm_company) and a loosely matching role."""
    url = (j.get("url") or "").split("?")[0].rstrip("/")
    jw, jc = _words(j.get("title")), norm_company(j.get("company"))
    best = None
    for e in cv_index():
        if url and url in e["posting"]: return e
        if e["co"] and jc and (e["co"] == jc or (len(e["co"]) <= len(jc) and any(jc[i:i + len(e["co"])] == e["co"] for i in range(len(jc) - len(e["co"]) + 1)))):
            if e["words"] and jw and len(e["words"] & jw) / min(len(e["words"]), len(jw)) >= 0.6: best = best or e
    return best


def cv_cell(j):
    e = cv_for(j)
    if not e: return ""
    u = lambda p: "file://" + urllib.parse.quote(p)
    return (f"<a href='{u(e['dir'])}'>CV folder</a>" + (f"<br><a href='{u(e['pdf'])}'>CV PDF</a>" if e["pdf"] else ""))


# ---------------------------------------------------------------- report
def report(jobs, status, since, path, reloc=False, banner=None):
    e = html.escape
    order = {"A": 0, "B": 1, "C": 2}
    jobs = sorted(jobs, key=lambda j: (bool(j.get("applied")), order.get(j["grade"], 3), -j["score"]))
    rows = "".join(
        f"<tr class='{'gApplied' if j.get('applied') else 'g' + j['grade']}'><td><b>{'—' if j.get('applied') else j['grade']}</b></td><td><a href='{e(j['url'])}' target='_blank'>{e(j['title'])}</a>"
        f"{'<br><small class=applied>already applied</small>' if j.get('applied') else ''}"
        f"{also_html(j, e)}</td><td>{e(j['company'])}</td>"
        f"<td>{e(j['where'])}<br><small>{e(j['mode'])}</small></td>"
        + (f"<td><b>{e(j.get('country') or '?')}</b><br><small>{e(j.get('visa') or '')}</small></td>" if reloc else "") +
        f"<td>{e(j['salary'] or 'not listed')}</td>"
        f"<td>{e(j.get('why') or '')}</td><td><small>{e(j['source'])}<br>{e((j['posted'] or '')[:10])}</small></td><td><small>{cv_cell(j)}</small></td></tr>"
        for j in jobs)
    stat = " · ".join(f"{k} {'✓ ' + str(v) if isinstance(v, int) else '✗ ' + e(v)}" for k, v in status.items())
    failed = isinstance(status.get("pracuj+theprotocol (Chrome)"), str)
    manual = "".join(f"<li><a href='{e(u)}' target='_blank'>{e(t)}</a></li>" for t, u in MANUAL_FALLBACK if failed or "pracuj" not in u and "theprotocol" not in u)
    counts = {g: sum(1 for j in jobs if j["grade"] == g and not j.get("applied")) for g in "ABC"}
    doc = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{'Relocation jobs' if reloc else 'Jobs'} {NOW:%a %d %b}</title><style>
:root{{--bg:#fbfaf7;--fg:#1c1c1c;--mut:#6b6b6b;--line:#e4e1da;--a:#e5f4e4;--b:#e7f1fb;--c:#f4f3f0;--link:#1f4e8c}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16171a;--fg:#e8e6e1;--mut:#9a978f;--line:#2c2d31;--a:#1d3320;--b:#1b2a3b;--c:#222327;--link:#8ab4f8}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.45 -apple-system,system-ui,sans-serif;margin:0;padding:24px 16px}}
h1{{margin:0 0 4px;font-size:22px}} p,small{{color:var(--mut)}} a{{color:var(--link)}}
table{{border-collapse:collapse;width:100%;margin-top:12px}} td,th{{padding:8px;border-bottom:1px solid var(--line);vertical-align:top;text-align:left}}
tr.gA{{background:var(--a)}} tr.gB{{background:var(--b)}} tr.gC{{background:var(--c)}} tr.gApplied{{opacity:.45;background:var(--c)}} .applied{{color:#b4561e}}
.wrap{{overflow-x:auto}} ul{{padding-left:18px}}</style>
{banner or ''}
<h1>{'RELOCATION: ' if reloc else ''}{len(jobs)} new jobs · A {counts['A']} · B {counts['B']} · C {counts['C']}</h1>
<p>Posted since {since.astimezone():%a %d %b %H:%M}. Grades: A strong, B good, C stretch.</p>
<div class=wrap><table><tr><th>Fit</th><th>Role</th><th>Company</th><th>Where</th>{'<th>Country · visa (Polish/EU citizen)</th>' if reloc else ''}<th>Salary</th><th>Why</th><th>Source</th><th>CV folder</th></tr>{rows}</table></div>
{''.join(['<h2>New LinkedIn messages (open LinkedIn to read)</h2><ul>'] + [f"<li>{e(m.get('from',''))}: {e(m.get('subject',''))} ({e(m.get('date',''))})</li>" for m in EMAIL_LI_MSGS] + ['</ul>']) if EMAIL_LI_MSGS else ''}
<h2>Check by hand (these sites block scripts)</h2><ul>{manual}</ul>
<p><small>Sources: {stat}</small></p>"""
    with open(path, "w") as f:
        f.write(doc)


# ---------------------------------------------------------------- health
def notify(title, msg):
    subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "{title}"'])


def write_last_run(result, detail):
    with open(LAST_RUN, "w") as f:
        f.write(f"{dt.date.today().isoformat()} {dt.datetime.now():%H:%M} {result} {detail}\n")


def online():
    """True if at least one of 3 hosts answers (any HTTP status counts; DNS/connect errors do not)."""
    for url in ("https://www.google.com", "https://www.cloudflare.com", "https://justjoin.it"):
        try:
            urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA}), timeout=8)
            return True
        except urllib.error.HTTPError:
            return True
        except Exception:
            continue
    return False


def fully_awake():
    """False during a macOS dark wake (Power Nap / maintenance): 'Graphics' is missing from the system capabilities."""
    try:
        out = subprocess.run(["pmset", "-g", "systemstate"], capture_output=True, text=True, timeout=10).stdout
        return "Graphics" in out if "Capabilities" in out else True
    except Exception:
        return True


RUN_DEADLINE_MIN = 45  # a run that takes longer (e.g. frozen by sleep, hung socket) is aborted and retried next hour


def start_guards():
    """Keep the Mac from idle-sleeping during the run, and abort a run that hangs or got frozen by sleep."""
    try: subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    except Exception: pass
    t0 = time.time()
    def watchdog():
        while True:
            time.sleep(30)
            if time.time() - t0 > RUN_DEADLINE_MIN * 60:
                msg = f"aborted after {RUN_DEADLINE_MIN} min (hung or the Mac slept mid-run); day not marked done, will retry hourly"
                try:
                    write_last_run("FAILED", msg); print("RUN ABORTED: " + msg, flush=True)
                    PROG.finish("FAILED", msg)
                except Exception: pass
                os._exit(3)
    threading.Thread(target=watchdog, daemon=True).start()


def wait_online(max_wait=600, step=30):
    waited = 0
    while not online():
        if waited >= max_wait: return False
        time.sleep(step); waited += step
    return True


# ---------------------------------------------------------------- main
_CO_SUFFIX = {"sp", "z", "o", "oo", "gmbh", "ltd", "limited", "sa", "s", "a", "inc", "llc", "plc", "ag", "bv", "se", "co", "corp", "group", "pvt", "spolka", "zoo", "ab", "nv", "srl"}


def norm_company(name):
    """Lowercase tokens without punctuation or legal/group suffixes ('Acme Sp. z o.o.' -> ('acme',))."""
    t = re.sub(r"[^\w]+", " ", (name or "").lower().replace("&", " and ")).split()
    core = [x for x in t if x not in _CO_SUFFIX]
    return tuple(core or t)


def is_applied(company, applied):
    """Whole-name match: an applied name matches only when its full token sequence appears in the company name."""
    c = norm_company(company)
    for a in applied:
        if a and any(c[i:i + len(a)] == a for i in range(len(c) - len(a) + 1)): return True
    return False


_LOC_RX = re.compile(r"visa|sponsor|work permit|right to work|working rights|relocat|on-?site|hybrid|\bremote\b|\boffice\b|\bUK\b|\bUS\b|\bEU\b|united (kingdom|states|arab)|\bUAE\b|china|singapore|dubai|london|sydney|australia|japan|hong kong|canada|germany|switzerland|netherlands|ireland|india|shanghai|\bHK\b", re.I)
_GAP_RX = re.compile(r"gap|missing|lack|\bno\b|\bnot\b|weak|outside|unknown|unclear|requires?|needs?|but|however|only|thin|limited|without", re.I)


def clean_why(j):
    """Safety net: drop clauses about visa/location/work mode from 'why'. Returns True if a clause was removed and no other gap remains."""
    w = j.get("why") or ""
    if j.get("grade") == "C" and "no sponsorship" in w.lower(): return False
    tag = re.search(r"\s*\((unverified)\)\s*$", w); suffix = " (unverified)" if tag else ""
    body = re.sub(r"\s*\(unverified\)\s*$", "", w)
    pre = ""
    m = re.match(r"(verified: )", body)
    if m: pre, body = m.group(1), body[m.end():]
    parts = [p.strip() for p in re.split(r"[;,.]\s+|;\s*", body) if p.strip()]
    loc_words = [x for x in re.findall(r"[A-Za-z]{4,}", (j.get("where") or "") + " " + (j.get("country") or "")) if x.lower() not in ("remote", "poland")]
    drop = lambda p: bool(_LOC_RX.search(p)) or any(re.search(r"\b" + re.escape(x) + r"\b", p, re.I) for x in loc_words)
    keep_p = [p for p in parts if not drop(p)]
    removed = len(keep_p) != len(parts)
    j["why"] = (pre + "; ".join(keep_p) + suffix) if keep_p else ""
    return removed and not any(_GAP_RX.search(p) for p in keep_p)


def grade_all(core, reloc, status):
    drop_excluded_tech(core, reloc, status)
    # already applied: not gradable; already Sonnet-verified rows ('verified:' on full posting text) keep their grade, only cleaned
    for j in core + reloc:
        if str(j.get("why") or "").startswith("verified:"): clean_why(j)
    core = [j for j in core if not j.get("applied") and not str(j.get("why") or "").startswith("verified:")]
    reloc = [j for j in reloc if not j.get("applied") and not str(j.get("why") or "").startswith("verified:")]
    provider = os.environ.get("LLM_PROVIDER", getattr(S, "LLM_PROVIDER", "claude")).lower()
    model = (os.environ.get("OPENROUTER_MODEL", getattr(S, "OPENROUTER_MODEL", "anthropic/claude-haiku-4.5"))
             if provider == "openrouter" else "haiku")
    for lst, cap, rl, key in ((core, 40, False, "haiku grading core"), (reloc, 25, True, "haiku grading relocation")):
        if not lst: continue
        try:
            PROG.set(phase=f"grading {'relocation' if rl else 'core'} ({provider}: {model}; {len(lst[:cap])} jobs)")
            if ai_grade(lst[:cap], rl):
                status[key] = len(lst[:cap])
                PROG.set(phase=f"Sonnet verify {'relocation' if rl else 'core'}")
                n = verify_top(lst[:cap], 10, ("A", "B")) if rl else verify_top(lst[:cap])
                if n: status["sonnet verified"] = status.get("sonnet verified", 0) + n
                redo = [j for j in lst[:cap] if clean_why(j)]   # only gap was visa/location: grade again on fit alone
                if redo:
                    for j in redo: j["why"] = ""
                    ai_grade(redo, rl)
                    for j in redo: clean_why(j)
                    status["regraded (location-only gap)"] = status.get("regraded (location-only gap)", 0) + len(redo)
        except Exception as ex:
            status[key] = f"{type(ex).__name__}"
    for j in core + reloc:
        if j.get("details_unknown") and "details unknown" not in str(j.get("why") or ""):
            j["why"] = ((j.get("why") or "") + " · details unknown, open the posting").strip(" ·")


def save_cache(day, core, reloc, status, since, failed, failed_key=(), paths=None, result="OK"):
    os.makedirs(CACHE, exist_ok=True)
    json.dump({"day": day, "saved": NOW.isoformat(), "since": since.isoformat(), "failed": bool(failed), "failed_key": list(failed_key),
               "result": result, "paths": paths, "status": status, "core": core, "reloc": reloc},
              open(os.path.join(CACHE, f"{day}.json"), "w"), ensure_ascii=False, default=str)


def from_cache(args):
    day = next((a for a in sys.argv[sys.argv.index("--from-cache") + 1:][:1] if not a.startswith("--")), dt.date.today().isoformat())
    d = json.load(open(os.path.join(CACHE, f"{day}.json")))
    core, reloc, status = d["core"], d["reloc"], d["status"]
    since = dt.datetime.fromisoformat(d["since"])
    applied = [norm_company(a) for a in re.findall(r"^- (.+)$", open(PROFILE).read().split("## Already applied")[-1], re.M)] if os.path.exists(PROFILE) else []
    for lst in (core, reloc):
        lst[:] = [j for j in lst if not EXCLUDED_COUNTRY_RX.search(" ".join([j["title"], j.get("tags") or "", j["where"] or ""]))]
        for j in lst: j["applied"] = is_applied(j["company"], applied)
    if "--regrade" in args:
        grade_all(core, reloc, status)
        save_cache(day, core, reloc, status, since, d["failed"], d.get("failed_key", []), d.get("paths"), d.get("result", "OK"))
    core = [j for j in core if j["grade"] != "X"][:25]
    reloc = [j for j in reloc if j["grade"] != "X"][:25]
    banner = ("<div style='background:#2e7d32;color:#fff;font:600 14px -apple-system,system-ui,sans-serif;padding:8px 16px;margin:-24px -16px 16px'>"
              f"Run OK (rebuilt from cache {day}{', regraded' if '--regrade' in args else ''})</div>")
    paths = []
    for lst, suffix, rl in ((core, "", False), (reloc, "-relocation", True)):
        path = os.path.join(REPORTS, f"{day}{suffix}-cache.html")
        report(lst, status, since, path, rl, banner); paths.append(path)
    print(f"from cache {day}: core {len(core)} (A {sum(j['grade']=='A' for j in core)}), relocation {len(reloc)} -> {paths}")
    if "--no-open" not in args:
        open_reports(paths)


# ---------------------------------------------------------------- live progress page
KEY_SOURCES = ("linkedin", "justjoin", "nofluffjobs")   # a failure of any of these makes the run PARTIAL
STATUS_HTML = os.path.join(REPORTS, "status.html")


class Progress:
    """Live status page for a run (reports/status.html; a --dry-run writes status-dry-run.html).

    Each source reports start, end and, where it can, sub-progress (PROG.tick: requests done/total + what it is doing).
    The page shows per-source run time and time since its last activity, and flags a running source that has been
    silent for STALL_S seconds as possibly stuck. Times tick in the browser; the data refreshes every 5 s."""
    COLORS = {"OK": ("#2e7d32", "#fff"), "PARTIAL": ("#f9a825", "#1c1c1c"), "FAILED": ("#c62828", "#fff")}
    STALL_S = 90

    def __init__(self):
        self.enabled = self.allow_open = self.opened = False
        self.path, self.foreground, self.title = STATUS_HTML, False, "Job digest run"
        self.t0, self.started = time.time(), dt.datetime.now()
        self.phase, self.src, self.final, self.note, self.links, self.elapsed = "starting", {}, None, "", [], 0
        self.phase_t, self.last_activity, self._last_write = time.time(), time.time(), 0.0
        self.lock = threading.RLock()

    def begin(self, enabled, allow_open, dry=False):
        """dry: a --dry-run writes its own page (status-dry-run.html, never the live status.html) and opens it in front."""
        self.enabled, self.allow_open = enabled, allow_open
        self.t0, self.started = time.time(), dt.datetime.now()   # the run starts now, not at import
        if dry:
            self.path, self.foreground, self.title = os.path.join(REPORTS, "status-dry-run.html"), True, "Job digest DRY RUN (nothing saved)"
        self.write()

    def set(self, phase=None, note=None):
        with self.lock:
            if phase and phase != self.phase: self.phase, self.phase_t = phase, time.time()
            if note is not None: self.note = note
            self.last_activity = time.time()
        self.write()

    def init_sources(self, names):
        with self.lock:
            for n in names: self.src[n] = {"state": "pending", "n": "", "err": ""}
        self.write()

    def source(self, name, state, n="", err=""):
        now = time.time()
        with self.lock:
            v = self.src.setdefault(name, {})
            if state == "running":
                tries = v.get("attempts", 0) + 1
                v.clear(); v.update(t_start=now, attempts=tries)
            v.update(state=state, n=n, err=err, seen=now)
            if state in ("ok", "error"): v["t_end"] = now
            if state == "ok" and v.get("total"): v["done"] = v["total"]   # sources may stop early (e.g. reached the last run's date)
            self.last_activity = now
            if self.phase.startswith("fetching sources"):
                running = [k for k, x in self.src.items() if x["state"] == "running"]
                done = sum(1 for x in self.src.values() if x["state"] in ("ok", "error"))
                self.phase = f"fetching sources {done} of {len(self.src)} done" + (f" (now: {', '.join(running[:3])})" if running else "")
        self.write()

    def tick(self, name, done=None, total=None, detail=None):
        """Sub-progress from inside a source: requests done/total and what it is doing now. Cheap: writes at most once a second."""
        now = time.time()
        with self.lock:
            v = self.src.get(name)
            if v is None: return
            if done is not None: v["done"] = done
            if total is not None: v["total"] = total
            if detail is not None: v["detail"] = detail
            v["seen"] = self.last_activity = now
        if now - self._last_write >= 1: self.write()

    def _nav(self):
        """Always-visible links: today's reports (or 'not ready yet'), the latest earlier reports, the tracker."""
        e = html.escape
        today = dt.date.today().isoformat()
        def a(fn, t): return f"<a href='{e(fn)}'>{e(t)}</a>"
        parts = []
        tc, tr = f"{today}.html", f"{today}-relocation.html"
        if os.path.exists(os.path.join(REPORTS, tc)): parts.append(a(tc, "Today: core"))
        if os.path.exists(os.path.join(REPORTS, tr)): parts.append(a(tr, "Today: relocation"))
        if not parts: parts.append("<span class=m>Today's reports: not ready yet (they open automatically when the run ends)</span>")
        prev = sorted(f for f in os.listdir(REPORTS) if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.html", f) and f != tc) if os.path.isdir(REPORTS) else []
        if prev:
            d0 = prev[-1][:10]
            parts.append(a(prev[-1], f"Previous ({d0}): core"))
            if os.path.exists(os.path.join(REPORTS, f"{d0}-relocation.html")): parts.append(a(f"{d0}-relocation.html", "relocation"))
        if os.path.exists(os.path.join(REPORTS, "applications.html")): parts.append(a("applications.html", "Applications tracker"))
        return "<p style='font-size:15px'>" + " · ".join(parts) + "</p>"

    def finish(self, result, note, links=()):
        with self.lock:
            self.final, self.note, self.links = result, note, list(links)
            self.phase = {"OK": "DONE", "PARTIAL": "DONE (partial)", "FAILED": "FAILED"}[result]
            self.elapsed = time.time() - self.t0
        self.write()

    @staticmethod
    def _dur(s):
        s = int(max(0, s)); return f"{s // 60}:{s % 60:02d}"

    def write(self):
        if not self.enabled: return
        try:
            with self.lock:
                self._last_write = now = time.time()
                e, ms = html.escape, (lambda t: int(t * 1000))
                live = not self.final
                # time cells: data-since (count up from), data-dur (fixed). JS keeps them ticking between refreshes.
                def since(t, cls=""):
                    return f"<span class='t {cls}' data-since='{ms(t)}'>{self._dur(now - t)}</span>" if live else self._dur(now - t)
                lab = {"pending": "<span class=m>pending</span>", "running": "<b class=r>running…</b>", "retrying": "<b class=r>retrying…</b>",
                       "ok": "<b class=g>OK</b>", "error": "<b class=x>error</b>"}
                names = sorted(self.src, key=lambda k: ({"running": 0, "error": 1, "pending": 2, "ok": 3}.get(self.src[k]["state"], 4),
                                                        k not in KEY_SOURCES, k))
                rows, stalled = "", []
                for k in names:
                    v = self.src[k]
                    st = v["state"]
                    prog = ""
                    if v.get("total"):
                        pct = 100 * v.get("done", 0) / max(v["total"], 1)
                        prog = (f"<div class=bar><i style='width:{pct:.0f}%'></i></div>"
                                f"<small>{v.get('done', 0)}/{v['total']} ({pct:.0f}%)</small>")
                    elif v.get("done"):
                        prog = f"<small>{v['done']} done</small>"
                    if v.get("detail"): prog += f"<div class=m><small>{e(str(v['detail'])[:110])}</small></div>"
                    if st == "running":
                        took = since(v["t_start"])
                        quiet = now - v.get("seen", v["t_start"])
                        if quiet > self.STALL_S: stalled.append(k)
                        act = since(v.get("seen", v["t_start"]), "quiet")
                    elif "t_end" in v:
                        took, act = self._dur(v["t_end"] - v["t_start"]), "<span class=m>–</span>"
                    else:
                        took = act = "<span class=m>–</span>"
                    att = f" <small class=m>(try {v['attempts']})</small>" if v.get("attempts", 1) > 1 else ""
                    rows += (f"<tr class='{st}'><td>{e(k)}{' <small class=m>key</small>' if k in KEY_SOURCES else ''}</td><td>{lab.get(st, e(st))}{att}</td>"
                             f"<td>{prog}</td><td>{took}</td><td>{act}</td><td>{e(str(v.get('n', '')))}</td><td class=x>{e(v.get('err', ''))}</td></tr>")
                counts = {s: sum(1 for v in self.src.values() if v["state"] == s) for s in ("ok", "error", "running", "pending")}
                summary = (f"<b>{counts['ok'] + counts['error']}</b> of <b>{len(self.src)}</b> sources done · "
                           f"<span class=g>{counts['ok']} OK</span> · <span class=x>{counts['error']} errors</span> · "
                           f"<span class=r>{counts['running']} running</span> · {counts['pending']} pending") if self.src else ""
                banner = ""
                if self.final:
                    bg, fg = self.COLORS[self.final]
                    links = " · ".join(f"<a href='{e(os.path.basename(p))}' style='color:{fg}'>{e(t)}</a>" for t, p in self.links)
                    banner = (f"<div style='background:{bg};color:{fg};padding:22px 16px;margin:-24px -16px 16px'>"
                              f"<div style='font:800 40px/1.1 -apple-system,system-ui,sans-serif'>{self.final}</div>"
                              f"<div style='font:600 16px/1.4 -apple-system,system-ui,sans-serif;margin-top:6px'>{e(self.note)}</div>"
                              f"<div style='margin-top:8px;font:600 16px -apple-system,system-ui,sans-serif'>{links}</div></div>")
                elif stalled:
                    banner = (f"<div class=warn>No activity for over {self.STALL_S} s from: <b>{e(', '.join(stalled))}</b>. "
                              f"It may be stuck (slow site or rate limit). The run aborts itself after {RUN_DEADLINE_MIN} min.</div>")
                elif now - self.last_activity > self.STALL_S:
                    banner = f"<div class=warn>No progress reported for {self._dur(now - self.last_activity)} (phase: {e(self.phase)}).</div>"
                refresh = "" if self.final else "<meta http-equiv=refresh content=5>"
                el = self._dur(self.elapsed) if self.final else since(self.t0)
                script = "" if self.final else (
                    "<script>(function(){function f(s){s=Math.max(0,Math.floor(s));return Math.floor(s/60)+':'+('0'+s%60).slice(-2)}"
                    f"function u(){{var n=Date.now();document.querySelectorAll('[data-since]').forEach(function(x){{var s=(n-x.dataset.since)/1000;"
                    f"x.textContent=f(s);if(x.classList.contains('quiet'))x.classList.toggle('x',s>{self.STALL_S});}});"
                    f"document.getElementById('upd').textContent=f((n-{ms(now)})/1000)}}"
                    "u();setInterval(u,1000)})()</script>")
                doc = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">{refresh}
<title>{'Job digest ' + (self.final or 'running')}</title><style>
:root{{--bg:#fbfaf7;--fg:#1c1c1c;--mut:#6b6b6b;--line:#e4e1da;--ok:#2e7d32;--run:#1f4e8c;--bad:#c62828;--warn:#fff4d6}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16171a;--fg:#e8e6e1;--mut:#9a978f;--line:#2c2d31;--ok:#6fcf74;--run:#8ab4f8;--bad:#ff8a80;--warn:#3a3020}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.45 -apple-system,system-ui,sans-serif;margin:0;padding:24px 16px}}
table{{border-collapse:collapse;width:100%;max-width:1100px}} td,th{{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
th{{font-size:13px;color:var(--mut);font-weight:600}} .t{{font-variant-numeric:tabular-nums}}
.m{{color:var(--mut)}} .g{{color:var(--ok)}} .r{{color:var(--run)}} .x{{color:var(--bad)}} h1{{font-size:20px;margin:0 0 6px}}
.bar{{width:140px;height:6px;background:var(--line);border-radius:3px;overflow:hidden;margin:4px 0 2px}} .bar i{{display:block;height:100%;background:var(--run)}}
tr.ok .bar i{{background:var(--ok)}} .warn{{background:var(--warn);border:1px solid #e0b84a;padding:10px 12px;border-radius:6px;margin:0 0 12px;max-width:1076px}}</style>
{banner}<h1>{e(self.title)}</h1>
{self._nav()}
<p>Started <b>{self.started:%a %d %b %H:%M:%S}</b> · elapsed <b class=t>{el}</b> · phase: <b>{e(self.phase)}</b>
{'' if self.final else f" <span class=m>(for {since(self.phase_t)})</span> · page data <span class='t m' id=upd>0:00</span> old"}</p>
<p>{summary}</p>
{'' if self.final or not self.note else f'<p class=m>{e(self.note)}</p>'}
<table><tr><th>Source</th><th>State</th><th>Progress</th><th>Run time</th><th>Last activity</th><th>Jobs kept</th><th>Error</th></tr>{rows}</table>{script}"""
                os.makedirs(REPORTS, exist_ok=True)
                tmp = self.path + ".tmp"
                with open(tmp, "w") as f: f.write(doc)
                os.replace(tmp, self.path)
                if self.allow_open and not self.opened:
                    self.opened = True
                    subprocess.run(["open"] + ([] if self.foreground else ["-g"]) + [self.path])
                    if self.foreground: bring_tab_to_front("file://" + self.path)
        except Exception:
            traceback.print_exc()



def bring_tab_to_front(url, wait=1.5):
    """`open` adds the page as a tab in Chrome's front window but may leave another tab active (or another window
    in front). Select the tab with this URL and bring its window and Chrome to the front. No-op if Chrome isn't running."""
    scr = ('on run argv\nset target to item 1 of argv\ntell application "Google Chrome"\nrepeat with w in windows\n'
           'set i to 0\nrepeat with t in tabs of w\nset i to i + 1\nif URL of t is target then\n'
           'set active tab index of w to i\nset index of w to 1\nactivate\nreturn "shown"\nend if\nend repeat\nend repeat\n'
           'end tell\nreturn "not found"\nend run')
    try:
        time.sleep(wait)   # give the browser a moment to create the tab
        subprocess.run(["osascript", "-e", scr, url], capture_output=True, timeout=20)
    except Exception:
        pass


def open_reports(paths, front=False):
    """Open the result pages in the default browser, in order. front=True (dry and interactive runs) also selects
    the first (core) page's tab and brings the browser forward; the 08:00 run just opens them, as before."""
    for p in reversed(paths):          # core (first) opens last, so it is the active tab
        subprocess.run(["open", p])
    if front and paths:
        bring_tab_to_front("file://" + paths[0])


PROG = Progress()


def run_banner(result, detail):
    if result == "OK":
        return (f"<div style='background:#2e7d32;color:#fff;font:600 14px -apple-system,system-ui,sans-serif;padding:8px 16px;margin:-24px -16px 16px'>"
                f"Run OK {dt.datetime.now():%H:%M}: {html.escape(detail)}</div>")
    bg, fg = Progress.COLORS[result]
    return (f"<div style='background:{bg};color:{fg};font:700 20px/1.3 -apple-system,system-ui,sans-serif;padding:16px;margin:-24px -16px 16px'>"
            f"{'PARTIAL RUN' if result == 'PARTIAL' else 'RUN FAILED'}: {html.escape(detail)}</div>")


def fetch_sources(names, since, status, retries=(30, 90)):
    """Fetch the named sources in parallel; key sources that fail are retried (backoff 30 s, 90 s) within the run."""
    alljobs = []

    def run(name):
        PROG.source(name, "running")
        try:
            res = SOURCES[name](since)
        except Exception as ex:
            err = f"{type(ex).__name__}: {str(ex)[:60]}"
            PROG.source(name, "error", err=err)
            return name, err
        kept = [j for j in res if keep(j, since)]
        PROG.source(name, "ok", n=len(kept))
        return name, kept

    def batch(ns):
        with ThreadPoolExecutor(8) as pool:
            for name, res in pool.map(run, ns):
                if isinstance(res, str): status[name] = res
                else: status[name] = len(res); alljobs.extend(res)

    PROG.init_sources(names)
    PROG.set(phase="fetching sources")
    batch(list(names))
    for i, wait in enumerate(retries, 1):
        bad = [k for k in KEY_SOURCES if k in names and isinstance(status.get(k), str)]
        if not bad: break
        PROG.set(phase=f"retry {i}/{len(retries)}: {', '.join(bad)} failed, waiting {wait} s")
        time.sleep(wait)
        PROG.set(phase=f"fetching (retry {i}/{len(retries)}): {', '.join(bad)}")
        batch(bad)
    return alljobs


def process(alljobs, status, since, seen, known_ids=()):
    """dedupe, drop seen, score, split core/relocation, check remote claims."""
    new = [j for j in dedupe(alljobs) if j["id"] not in seen and j["url"] not in seen and j["id"] not in known_ids
           and not any(k in seen for k in dup_keys(j))]
    applied = [norm_company(a) for a in re.findall(r"^- (.+)$", open(PROFILE).read().split("## Already applied")[-1], re.M)] if os.path.exists(PROFILE) else []
    for j in new:
        j["score"] = score(j)
        j["applied"] = is_applied(j["company"], applied)
        rule_grade(j)
    new = sorted(new, key=lambda j: -j["score"])
    for j in new:
        j["region"] = region(j)
        if j["region"] == "reloc":
            j["country"], j["visa"] = country_of(j["where"])
    core = [j for j in new if j["region"] == "core"][:60]
    reloc = [j for j in new if j["region"] == "reloc"][:25]
    # Location truth: remote-board labels are often wrong; check the employer's own board, drop US/Canada-only jobs.
    checked = []
    for j in core:
        if j["source"] in REMOTE_SOURCES or (j["source"] == "linkedin" and j["mode"] == "remote"):
            v = verify_remote(j)
            if v is False:
                status["dropped: employer says US/Canada only"] = status.get("dropped: employer says US/Canada only", 0) + 1
                continue
            if v is None and not j["where"].startswith("company site"):
                j["where"] = "Remote · location not verified"
            j["verified"] = v
        checked.append(j)
    core = checked
    if LANG_DROPS: status["dropped: language required"] = status.get("dropped: language required", 0) + len(LANG_DROPS)
    if COUNTRY_DROPS: status["dropped: excluded country"] = status.get("dropped: excluded country", 0) + len(COUNTRY_DROPS)
    del LANG_DROPS[:], COUNTRY_DROPS[:]
    status["core candidates"] = status.get("core candidates", 0) + len(core)
    status["relocation candidates"] = status.get("relocation candidates", 0) + len(reloc)
    return core, reloc


def top(lst, n=25):
    order = {"A": 0, "B": 1, "C": 2}
    ok = [j for j in lst if j.get("grade") != "X"]
    return sorted(ok, key=lambda j: (bool(j.get("applied")), order.get(j["grade"], 3), -j["score"]))[:n]


def report_paths(today, d=None):
    if d and d.get("paths"): return d["paths"]
    return [os.path.join(REPORTS, f"{today}.html"), os.path.join(REPORTS, f"{today}-relocation.html")]


def retry_run(args, state, d, keys, today):
    """Later runs of a PARTIAL day: re-fetch only the failed key sources, merge NEW jobs into today's cache + reports."""
    since = dt.datetime.fromisoformat(d["since"])
    fs, rs, gs = {}, {}, {}
    jobs = fetch_sources(keys, since, fs)
    still = [k for k in keys if isinstance(fs.get(k), str)]
    PROG.set(phase="filtering")
    known = {j["id"] for j in d["core"] + d["reloc"]}
    seen = state["seen"]
    core_new, reloc_new = process(jobs, rs, since, seen, known)
    if "--no-ai" not in args: grade_all(core_new, reloc_new, gs)
    status = d["status"]
    for k in keys: status[k] = fs[k]
    for k, v in rs.items():
        status[k] = status[k] + v if isinstance(v, int) and isinstance(status.get(k), int) else v
    for k, v in gs.items(): status[k + " (retry)"] = v
    d["core"] += core_new; d["reloc"] += reloc_new
    d["failed_key"] = [k for k in d.get("failed_key", []) if k not in keys] + [k for k in still if k in KEY_SOURCES]
    result = "PARTIAL" if d["failed_key"] else "OK"
    d["result"] = result
    PROG.set(phase="writing reports")
    tc, tr = top(d["core"]), top(d["reloc"])
    n_src = len(SOURCES)
    n_err = sum(1 for k in SOURCES if isinstance(status.get(k), str))
    ids = {j["id"] for j in core_new + reloc_new}
    nc, nr = sum(j["id"] in ids for j in tc), sum(j["id"] in ids for j in tr)
    recovered = [k for k in keys if k not in still]
    detail = f"{n_src - n_err} sources OK, {n_err} failed" + (f" (key failed: {', '.join(still)})" if still else "") + f", {len(tc)} core / {len(tr)} relocation jobs"
    banner = run_banner(result, (f"key sources failed: {', '.join(still)} (retrying hourly). " if still else "") + detail)
    paths = report_paths(today, d)
    for lst, p, rl in ((tc, paths[0], False), (tr, paths[1], True)):
        report(lst, status, since, p, rl, banner)
    for j in tc + tr:
        if j["id"] in ids: mark_seen(seen, j, today)
    json.dump(state, open(STATE, "w"), indent=0)
    d["saved"] = NOW.isoformat()
    json.dump(d, open(os.path.join(CACHE, f"{today}.json"), "w"), ensure_ascii=False, default=str)
    write_last_run(result, detail + f" (retry recovered: {', '.join(recovered) or 'nothing'}, +{nc} core / +{nr} relocation)")
    print(f"retry {keys}: recovered {recovered}, still failing {still}; +{nc} core +{nr} relocation -> {paths}")
    print(json.dumps(status, ensure_ascii=False))
    if "--no-open" not in args:
        open_reports(paths)
        notify("Job digest " + result, f"retry recovered {', '.join(recovered) or 'nothing'}: +{nc} core / +{nr} relocation" + (f"; still failing: {', '.join(still)}" if still else ""))
    PROG.finish(result, f"retry of {', '.join(keys)}: recovered {', '.join(recovered) or 'nothing'}, +{nc} core / +{nr} relocation new jobs"
                + (f"; still failing: {', '.join(still)}" if still else ""),
                [("Core report", paths[0]), ("Relocation report", paths[1])])


def main():
    args = set(sys.argv[1:])
    if "--from-cache" in args: return from_cache(args)
    if dt.datetime.now().hour < EARLIEST_HOUR and not args & {"--force", "--dry-run"}:
        print(f"{dt.datetime.now():%Y-%m-%d %H:%M} before {EARLIEST_HOUR}:00 local, not running (use --force)"); return
    if not fully_awake() and not args & {"--force", "--dry-run"}:
        print(f"{dt.datetime.now():%Y-%m-%d %H:%M} Mac in dark wake (asleep), not running; next hourly try"); return
    start_guards()
    state = json.load(open(STATE)) if os.path.exists(STATE) else {"seen": {}, "last_run": None}
    today = dt.date.today().isoformat()
    dry = "--dry-run" in args
    only = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--only=")), None)
    if "--only" in sys.argv[1:]: only = sys.argv[sys.argv.index("--only") + 1]
    if only:
        names = [n.strip() for n in only.split(",")]
        for n in list(SOURCES):
            if n not in names: del SOURCES[n]
    cache_file = os.path.join(CACHE, f"{today}.json")
    cached = json.load(open(cache_file)) if os.path.exists(cache_file) else None
    if "--add" in sys.argv[1:]:   # e.g. --add chrome: fetch these sources now and merge new jobs into today's reports
        alias = {"chrome": "pracuj+theprotocol (Chrome)"}
        keys = [alias.get(k.strip(), k.strip()) for k in sys.argv[sys.argv.index("--add") + 1].split(",")]
        keys = [k for k in keys if k in SOURCES]
        PROG.begin(enabled=True, allow_open="--no-open" not in args)
        if not keys or not cached:
            PROG.finish("FAILED", "nothing to add: unknown source" if not keys else "no daily run today yet: run the daily digest first")
            return
        PROG.set(note=f"adding {', '.join(keys)} to today's results")
        return retry_run(args, state, cached, keys, today)
    done_today = state.get("last_day") == today and "--force" not in args and not dry
    retry_keys = [k for k in (cached or {}).get("failed_key", []) if k in SOURCES] if done_today and cached and not only else []
    PROG.begin(enabled=True, allow_open="--no-open" not in args and (dry or not done_today or bool(retry_keys)), dry=dry)
    if done_today and not retry_keys:
        last = open(LAST_RUN).read().strip() if os.path.exists(LAST_RUN) else ""
        m = re.match(r"\S+ \S+ (OK|PARTIAL|FAILED)\b", last)
        links = [(t, p) for t, p in zip(("Core report", "Relocation report"), report_paths(today, cached)) if os.path.exists(p)]
        PROG.finish(m.group(1) if m else "OK", f"Already ran today, nothing to do. Last run: {last}", links)
        print("already ran today"); return
    PROG.set(phase="connectivity check")
    if not wait_online(0 if dry else 600):
        if retry_keys:
            PROG.finish("PARTIAL", f"offline: retry of {', '.join(retry_keys)} postponed, will retry hourly")
            print("offline; partial retry postponed"); sys.exit(1)
        write_last_run("FAILED", "no internet")
        print("no internet; not marking the day done")
        if not dry: notify("Job digest FAILED", "no internet, will retry")
        PROG.finish("FAILED", "no internet; the day is not marked done, will retry hourly")
        sys.exit(1)
    if retry_keys:
        PROG.set(note=f"PARTIAL day: retrying only {', '.join(retry_keys)}")
        return retry_run(args, state, cached, retry_keys, today)
    last = ts(state.get("last_run"))
    since = max(last or NOW - dt.timedelta(hours=24), NOW - dt.timedelta(days=4))
    since = min(since, NOW - dt.timedelta(hours=24))  # always look back at least 24h

    status = {}
    alljobs = fetch_sources(list(SOURCES), since, status, retries=() if dry else (30, 90))
    PROG.set(phase="filtering")
    n_src = len(SOURCES)
    errs = [v for v in status.values() if isinstance(v, str)]
    n_err = len(errs)
    failed_run = n_src > 0 and n_err * 2 > n_src
    reason = max(set(e.split(":")[0] for e in errs), key=lambda k: sum(e.startswith(k) for e in errs)) if errs else ""
    if failed_run and any(("URLError" in e or "gaierror" in e or "Name or service" in e or "nodename" in e) for e in errs):
        reason = "network/DNS errors"
    fk = [k for k in KEY_SOURCES if isinstance(status.get(k), str)]
    result = "FAILED" if failed_run else "PARTIAL" if fk else "OK"
    detail = f"{n_src - n_err} sources OK, {n_err} failed" + (f" (key failed: {', '.join(fk)})" if fk else "")
    if failed_run: banner = run_banner("FAILED", f"{n_err} of {n_src} sources errored ({reason})")
    elif fk: banner = run_banner("PARTIAL", f"key sources failed: {', '.join(fk)} (retrying hourly). {detail}")
    else: banner = run_banner("OK", detail)

    seen = state["seen"]
    core, reloc = process(alljobs, status, since, seen)

    if "--no-ai" not in args and not dry and not failed_run:
        grade_all(core, reloc, status)
    core_all, reloc_all = core, reloc
    core, reloc = top(core_all), top(reloc_all)
    paths = [os.path.join(REPORTS, f"{today}.html"), os.path.join(REPORTS, f"{today}-relocation.html")]
    if dry:
        print(json.dumps(status, ensure_ascii=False))
        print(result, f"{n_src - n_err}/{n_src} sources OK; reason={reason!r}")
        for name, lst in (("CORE", core), ("RELOCATION", reloc)):
            print(f"== {name} {len(lst)}")
            for j in lst: print(f"{j['score']:>3} {j['source']:<22} {j['title'][:55]} | {j['company'][:20]} | {j['where'][:40]} | {j.get('country','')}")
        # Same reports and auto-open as a live run, under -dry-run names, so the opening is testable without
        # saving anything (no cache, no seen-state, no last-run, no notification). Grades are rule scores (no AI).
        PROG.set(phase="writing dry-run reports")
        os.makedirs(REPORTS, exist_ok=True)
        dpaths = [os.path.join(REPORTS, f"{today}-dry-run.html"), os.path.join(REPORTS, f"{today}-relocation-dry-run.html")]
        dbanner = run_banner(result, f"DRY RUN, nothing saved; rule scores only, no AI grades. {detail}")
        for lst, p, rl in ((core, dpaths[0], False), (reloc, dpaths[1], True)):
            report(lst, status, since, p, rl, dbanner)
        PROG.finish(result, f"dry run: {n_src - n_err}/{n_src} sources OK; {len(core)} core / {len(reloc)} relocation new jobs (nothing saved)",
                    [("Core results (dry run)", dpaths[0]), ("Relocation results (dry run)", dpaths[1])])
        if "--no-open" not in args:
            open_reports(dpaths, front=True)
        print("dry-run reports:", *dpaths)
        return

    PROG.set(phase="writing reports")
    os.makedirs(REPORTS, exist_ok=True)
    paths = [p if not os.path.exists(p) else p.replace(".html", f"-{NOW.astimezone():%H%M}.html") for p in paths]
    save_cache(today, core_all, reloc_all, status, since, failed_run, fk, paths, result)
    for lst, p, rl in ((core, paths[0], False), (reloc, paths[1], True)):
        report(lst, status, since, p, rl, banner)
        if not failed_run:
            for j in lst: mark_seen(seen, j, today)
    links = [("Core report", paths[0]), ("Relocation report", paths[1])]
    if failed_run:
        write_last_run("FAILED", f"{n_err} of {n_src} sources errored ({reason})")
        print(f"RUN FAILED: {n_err} of {n_src} sources errored ({reason}); day not marked done")
        if "--no-open" not in args:
            open_reports(paths)
            notify("Job digest FAILED", f"{n_err} of {n_src} sources errored, will retry")
        PROG.finish("FAILED", f"{n_err} of {n_src} sources errored ({reason}); day not marked done, will retry hourly", links)
        sys.exit(1)
    cutoff = (dt.date.today() - dt.timedelta(days=60)).isoformat()
    state["seen"] = {k: v for k, v in seen.items() if v >= cutoff}
    state.update(last_run=NOW.isoformat(), last_day=today)
    json.dump(state, open(STATE, "w"), indent=0)
    ac = sum(1 for j in core if j["grade"] == "A"); ar = sum(1 for j in reloc if j["grade"] == "A")
    print(f"core {len(core)} (A {ac}) -> {paths[0]}; relocation {len(reloc)} (A {ar}) -> {paths[1]}"); print(json.dumps(status, ensure_ascii=False))
    if "--no-open" not in args:
        open_reports(paths)
        notify("Job digest " + result, (f"PARTIAL: {', '.join(fk)} failed, " if fk else "OK: ") + f"{len(core)} core / {len(reloc)} relocation jobs")
    write_last_run(result, f"{detail}, {len(core)} core / {len(reloc)} relocation jobs")
    PROG.finish(result, f"{detail}; {len(core)} core / {len(reloc)} relocation jobs" + ("; failed key sources are retried hourly" if fk else ""), links)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        PROG.finish("FAILED", "crashed: " + traceback.format_exc().strip().splitlines()[-1][:200])
        sys.exit(1)
