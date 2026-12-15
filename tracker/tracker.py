#!/usr/bin/env python3
"""Zero-token renderer: applications.json -> ~/job-digest/reports/applications.html (+ profile.md already-applied merge).

Optional per-application fields (hand-maintained, kept by merge_patch.py):
  "rate": {"text": "150 PLN/h offered (asked 200)", "pln_month": 24000, "basis": "B2B net, 160h"}
  "offer_chance": 0-100   (estimate; default by status if missing)
  "confidence": "high" | "medium" | "low"   (how solid the estimate is)
  "chance_note": short reason for the estimate
  "long_term": true   (keep watching even after accepting another job; shown in the Long-term watchlist)
"""
import json, os, re, sys, html, datetime as dt, subprocess, glob
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobkit import S, path
J = os.path.join(path("TRACKER_DATA"), "applications.json")
OUT = os.path.join(path("DIGEST_DATA"), "reports", "applications.html")   # next to the digest reports (shared nav)
PROFILE = os.path.join(path("DIGEST_DATA"), "profile.md")
TODAY = dt.date.fromisoformat(os.environ.get("TRACKER_TODAY", dt.date.today().isoformat()))
ORDER = ["applied","ack","screen","interview","offer","accepted","rejected","ghosted","withdrawn"]
ACTIVE = ("screen","interview","offer")
CLOSED = ("rejected","withdrawn")
DONE = ("accepted",)  # signed: not part of the open pipeline or the chance sums
DEFAULT_CHANCE = {"applied":3,"ack":3,"screen":12,"interview":25,"offer":60,"accepted":100,"ghosted":1,"rejected":0,"withdrawn":0}

def rtype(r):
    s = r.lower()
    if "architect" in s: return "Architect"
    if re.search(r"\bai\b|agentic|llm", s): return "AI"
    if re.search(r"manager|head of|engineering lead|team lead|director|\bvp\b|lead (software|engineer)", s) and not re.search(r"project|program", s): return "EM"
    if re.search(r"project|program|delivery", s): return "PM/Delivery"
    return "Senior IC"

def d(s):
    try: return dt.date.fromisoformat(s)
    except Exception: return None

def derive(a):
    ap, lst = d(a.get("applied_date","")), d(a.get("last_event_date","")) or d(a.get("applied_date",""))
    st = a["status"]; age = (TODAY - ap).days if ap else 0
    quiet = (TODAY - lst).days if lst else 0
    if st in ("applied","ack") and age > 21: st = "ghosted"
    due = ""
    if st in ("applied","ack","ghosted") and ap and 7 < age <= 45: due = (ap + dt.timedelta(days=7)).isoformat()
    if st in ACTIVE and quiet > 7: due = (lst + dt.timedelta(days=7)).isoformat()
    if (a.get("where") or {}).get("chase") is not None and st not in ("rejected","withdrawn","ghosted"): due = a["where"]["chase"]
    nxt = a.get("next_action") or ("Follow up (no reply %dd)" % age if due else "")
    ch = a.get("offer_chance")
    if ch is None: ch = DEFAULT_CHANCE.get(st, 0) if not (st == "ghosted" and age > 45) else 0
    return st, due, nxt, age, int(ch)

E = html.escape
def link(p, t): return f'<a href="{E(p)}" target="_blank">{t}</a>' if p else ""
def fmt_pln(v): return f"{v/1000:.1f}k" if v else ""

CSS = """
.viz-root{color-scheme:light;--surface-0:#f6f7f9;--surface-1:#ffffff;--border:#e3e5e8;--grid:#eceef1;
 --text-primary:#191919;--text-secondary:#666666;--text-muted:#8a8f98;--accent:#257de0;--accent-soft:#e8f1fc;
 --s-offer:#0aac23;--s-accepted:#0b7a3b;--s-interview:#257de0;--s-screen:#00b894;--s-applied:#8a9099;--s-ghosted:#8a9099;--s-rejected:#dc3c3d;--s-withdrawn:#6a4ce2;--c-open:#257de0;--c-signed:#008a17;--c-closed:#8a9099;--band:#f4f5f7;
 --warn:#fbb315;--warn-bg:#fff6df;--bar:#257de0;--bar-track:#eef1f5;
 --f1:#84b9f3;--f2:#519ced;--f3:#257de0;--f4:#1b64be;--f5:#1757ac}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-0:#111214;--surface-1:#191919;--border:#2c2e33;--grid:#26282c;
 --text-primary:#efefef;--text-secondary:#9c9c9c;--text-muted:#7b7f86;--accent:#338ced;--accent-soft:#16263a;
 --s-offer:#0aac23;--s-accepted:#3fcf7a;--s-interview:#338ced;--s-screen:#00a888;--s-applied:#8a8d93;--s-ghosted:#8a8d93;--s-rejected:#eb6263;--s-withdrawn:#9887ef;--c-open:#338ced;--c-signed:#0aac23;--c-closed:#8a8d93;--band:#202124;
 --warn:#fbb315;--warn-bg:#2e2611;--bar:#338ced;--bar-track:#24272c;
 --f1:#1757ac;--f2:#1b64be;--f3:#2370cd;--f4:#338ced;--f5:#6aabf1}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface-0)}
.viz-root{font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;color:var(--text-primary);background:var(--surface-0);min-height:100vh;padding:28px 32px 60px;max-width:1440px;margin:0 auto}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
header{display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:12px;margin-bottom:20px}
h1{font-size:24px;margin:0;letter-spacing:-.01em}
.sub{color:var(--text-secondary);font-size:13px;margin-top:4px}
nav a{font-size:13px;margin-left:14px}
h2{font-size:15px;margin:32px 0 12px;font-weight:650}
h2 .hint{font-weight:400;color:var(--text-muted);font-size:12px;margin-left:8px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:14px 16px}
.tile .v{font-size:28px;font-weight:650;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.tile .l{color:var(--text-secondary);font-size:12px;margin-top:2px}
.tile.hl{border-color:var(--s-offer);box-shadow:inset 3px 0 0 var(--s-offer)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:14px;padding:16px 18px;display:flex;flex-direction:column;gap:10px}
.card.overdue{box-shadow:inset 0 3px 0 var(--warn)}
.card .top{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}
.card .co{font-weight:650;font-size:16px}
.card .role{color:var(--text-secondary);font-size:13px}
.chance{text-align:right;min-width:72px}
.chance .pct{font-size:26px;font-weight:650;font-variant-numeric:tabular-nums;line-height:1}
.chance .cf{font-size:11px;color:var(--text-muted);margin-top:4px;white-space:nowrap}
.meter{height:6px;background:var(--bar-track);border-radius:3px;overflow:hidden}
.meter i{display:block;height:100%;background:var(--bar);border-radius:3px}
.kv{display:grid;grid-template-columns:78px 1fr;gap:4px 10px;font-size:13px}
.kv dt{color:var(--text-muted)}.kv dd{margin:0}
.due-chip{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;background:var(--warn-bg);color:var(--text-primary);border:1px solid var(--warn)}
.pill{display:inline-flex;align-items:center;gap:6px;font-size:12px;padding:2px 9px 2px 7px;border-radius:999px;border:1px solid var(--border);background:var(--surface-1);white-space:nowrap}
.pill::before{content:"";width:8px;height:8px;border-radius:50%;background:var(--dot,#999)}
.pill.offer{--dot:var(--s-offer)}.pill.accepted{--dot:var(--s-accepted);font-weight:600}.lt{display:inline-block;font-size:10px;padding:0 6px;margin-left:6px;border-radius:8px;border:1px solid var(--s-interview);color:var(--s-interview);vertical-align:middle}.pill.interview{--dot:var(--s-interview)}.pill.screen{--dot:var(--s-screen)}.pill.applied,.pill.ack{--dot:var(--s-applied)}
.pill.ghosted{--dot:var(--s-ghosted)}.pill.rejected{--dot:var(--s-rejected)}.pill.withdrawn{--dot:var(--s-withdrawn)}
.conf{display:inline-flex;gap:2px;vertical-align:middle;margin-right:4px}.conf b{width:5px;height:9px;border-radius:1px;background:var(--bar-track)}.conf b.on{background:var(--text-secondary)}
.panel{background:var(--surface-1);border:1px solid var(--border);border-radius:14px;padding:18px 20px}
.grid2{display:grid;grid-template-columns:1.4fr 1fr;gap:14px}@media(max-width:1000px){.grid2{grid-template-columns:1fr}}
.hbar{display:grid;grid-template-columns:180px 1fr 120px;align-items:center;gap:10px;padding:5px 0;font-size:13px;position:relative}
.hbar .lab{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.hbar .track{height:18px;position:relative}
.hbar .fill{position:absolute;left:0;top:0;bottom:0;background:var(--bar);border-radius:0 4px 4px 0}
.hbar .val{font-variant-numeric:tabular-nums;color:var(--text-secondary);font-size:12px}
.hbar:hover{background:var(--accent-soft);border-radius:6px}
.axis{display:grid;grid-template-columns:180px 1fr 120px;gap:10px;font-size:11px;color:var(--text-muted)}
.axis .ticks{display:flex;justify-content:space-between;border-top:1px solid var(--grid);padding-top:4px}
.funnel .row{display:grid;grid-template-columns:96px 1fr 70px;gap:10px;align-items:center;margin:6px 0;font-size:13px}
.funnel .b{height:22px;border-radius:0 4px 4px 0;display:flex;align-items:center;padding-left:8px;color:#fff;font-size:12px;font-weight:600;min-width:28px}
.funnel .cv{color:var(--text-muted);font-size:12px;text-align:right}
table{border-collapse:collapse;width:100%;font-size:13px}\ntable.grp{table-layout:fixed}table.grp th:nth-child(1){width:20%}table.grp th:nth-child(2){width:6%}table.grp th:nth-child(3){width:13%}table.grp th:nth-child(4){width:8%}table.grp th:nth-child(5){width:26%}table.grp th:nth-child(6){width:8%}table.grp th:nth-child(7){width:14%}table.grp th:nth-child(8){width:5%}\ndetails summary{list-style:none}
th{color:var(--text-muted);font-weight:600;text-align:left;font-size:12px;padding:8px 10px;border-bottom:1px solid var(--border);position:sticky;top:0;background:var(--surface-1);cursor:pointer;user-select:none}
td{padding:8px 10px;border-bottom:1px solid var(--grid);vertical-align:top}
tr.due td:first-child{box-shadow:inset 3px 0 0 var(--warn)}
tr.closed td{color:var(--text-muted)}
td.num{font-variant-numeric:tabular-nums;text-align:right}
.toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
.toolbar input{font:inherit;padding:6px 10px;border-radius:8px;border:1px solid var(--border);background:var(--surface-0);color:var(--text-primary);min-width:240px}
.fbtn{font:inherit;font-size:12px;padding:4px 10px;border-radius:999px;border:1px solid var(--border);background:var(--surface-0);color:var(--text-secondary);cursor:pointer}
.fbtn.on{background:var(--accent);border-color:var(--accent);color:#fff}
.tablewrap{max-height:70vh;overflow:auto;border-radius:10px}
.mut{color:var(--text-muted)}.small{font-size:12px}
.wkchart{width:100%;height:auto;display:block;margin-top:8px}.wkchart .ax{font-size:10px;fill:var(--text-muted)}.wkchart rect[data-tip]:hover{fill:var(--accent-soft);fill-opacity:.35}
.chhead{display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;align-items:center}.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--text-secondary)}
.lg{display:inline-flex;align-items:center;gap:6px}.lg i{width:10px;height:10px;border-radius:2px;display:inline-block}
.rchart{width:100%;height:auto;display:block;margin-top:6px}.rchart .rl{font-size:14px;fill:var(--text-primary);font-weight:500}.rchart .rl.dim{fill:var(--text-secondary);font-weight:400}.rchart .rv{font-variant-numeric:tabular-nums}.rchart .rax{font-size:12px;fill:var(--text-secondary)}.rchart .rref{font-size:12px;fill:var(--text-primary);font-weight:600}.rchart .rgh{font-size:12px;fill:var(--text-secondary);font-weight:700;letter-spacing:.06em;text-transform:uppercase}.rchart .hit:hover{fill:var(--text-primary);fill-opacity:.06}
.where td{vertical-align:top;line-height:1.45}.where .pill{margin-top:6px}.wlast{margin-bottom:3px}.wdate{font-weight:600;font-variant-numeric:tabular-nums}.wsrc{font-size:11px;padding:1px 6px;border-radius:8px;border:1px solid var(--border);color:var(--text-secondary)}.wchip{display:inline-block;font-size:12px;font-weight:600;padding:2px 8px;border-radius:10px;border:1px solid var(--border)}.wchip.due{background:var(--warn);color:#0b0b0b;border-color:var(--warn)}
.split{display:flex;gap:2px;height:12px;margin-top:14px;border-radius:4px;overflow:hidden}.split div{min-width:3px}
.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}@media(max-width:1100px){.grid3{grid-template-columns:1fr}}
table.procs td{padding:6px 10px}
#tip{position:fixed;pointer-events:none;background:#ffffff;color:#191919;border:1px solid #c2c2c2;border-radius:8px;padding:10px 12px;font:13px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.25);display:none;max-width:340px;z-index:1000}#tip b{color:#000;font-size:14px}@media (prefers-color-scheme:dark){#tip{background:#2a2b2e;color:#efefef;border-color:#55585e;box-shadow:0 6px 24px rgba(0,0,0,.6)}#tip b{color:#fff}}
"""

JS = """
const tip=document.getElementById('tip');
document.querySelectorAll('[data-tip]').forEach(el=>{
 el.addEventListener('mousemove',e=>{tip.innerHTML=el.dataset.tip;tip.style.display='block';
  const x=Math.min(e.clientX+14,innerWidth-tip.offsetWidth-8);tip.style.left=x+'px';tip.style.top=Math.min(e.clientY+14,innerHeight-tip.offsetHeight-8)+'px'});
 el.addEventListener('mouseleave',()=>tip.style.display='none')});
const rows=[...document.querySelectorAll('table.grp tbody tr')];
document.getElementById('q').oninput=e=>{const q=e.target.value.toLowerCase();let n=0;
 rows.forEach(r=>{const ok=!q||r.textContent.toLowerCase().includes(q);r.style.display=ok?'':'none';if(ok)n++;
  const d=r.closest('details');if(d&&q&&ok)d.open=true});
 document.getElementById('cnt').textContent=q?n+' match':''};
"""


PROGRESS_EV = ("screen","interview","offer","invite")
def reached(a):
    """Did this application get past the CV stage (recruiter screen or later)?"""
    return a["_st"] in ("screen","interview","offer","accepted") or bool(a.get("reached")) or any(e["type"] in PROGRESS_EV for e in a["events"])
def first_reply(a):
    ap = d(a.get("applied_date",""))
    ds = [d(e["date"]) for e in a["events"] if e["type"] not in ("ack","note","recruiter") and d(e["date"])]
    ds = [x for x in ds if ap and x >= ap]
    return (min(ds) - ap).days if ds and ap else None
def median(xs):
    xs = sorted(xs); n = len(xs)
    return None if not n else (xs[n//2] if n % 2 else (xs[n//2-1] + xs[n//2]) / 2)

def rate_refs():
    """Dashed reference lines on the rates chart, from personal settings TRACKER_RATE_REFS: [(PLN/h or rate dict, label)].
    The first label is anchored left of its line, the others right."""
    out = []
    for i, (val, name) in enumerate(getattr(S, "TRACKER_RATE_REFS", [])):
        v = val if isinstance(val, (int, float)) else rate_eq(val)[0]
        out.append((v, f"{name} · {v:.0f}", "start" if i == 0 else "end", 6 if i == 0 else -6))
    return out


FX = {"PLN":1.0,"EUR":4.45,"USD":4.10,"CHF":4.77}  # NBP mid-rates 10 Dec 2026
HOURS = {"h":1,"day":8,"month":160,"year":1920}
UOP_UPLIFT = 1.2
def rate_eq(r):
    """B2B-equivalent PLN/h (lo, hi) for a structured rate, or None."""
    if not r or "lo" not in r: return None
    k = FX.get(r.get("cur","PLN"), 1) / HOURS.get(r.get("unit","h"), 1) * (UOP_UPLIFT if r.get("contract") == "UoP" else 1)
    return (r["lo"] * k, (r.get("hi") or r["lo"]) * k)
def norm_rates(apps):
    for a in apps:
        r = a.get("rate"); q = rate_eq(r)
        if q:
            r["pln_month"] = int(round((q[0] + q[1]) / 2 * 160, -2))
            r["basis"] = f'≈{q[0]:.0f}{"–%.0f" % q[1] if q[1] - q[0] > 1 else ""} PLN/h B2B-equiv.' + (" (UoP gross ×1.2)" if r.get("contract") == "UoP" else "")

def rates_html(apps):
    rated = [a for a in apps if rate_eq(a.get("rate"))]
    if not rated: return ""
    grp = lambda a: "signed" if a["_st"] == "accepted" else ("open" if a["_st"] in ("offer","interview","screen") else "closed")
    COL = {"signed":"var(--c-signed)","open":"var(--c-open)","closed":"var(--c-closed)"}
    mid = lambda a: sum(rate_eq(a["rate"])) / 2
    gi = {"signed":0,"open":1,"closed":2}
    rated.sort(key=lambda a: (gi[grp(a)] > 1, -mid(a)))
    mx = max(rate_eq(a["rate"])[1] for a in rated)
    top = int((mx + 49) // 50 * 50)
    W, L, RW, rh, GH = 1300, 230, 90, 30, 34
    pw = W - L - RW
    X = lambda v: L + pw * v / top
    rows_y = []; y = 0; prev = None
    for a in rated:
        g = gi[grp(a)] > 1
        if g != prev: heads = (y, "Closed / no outcome" if g else "Signed & still open"); rows_y.append(("H",) + heads); y += GH; prev = g
        rows_y.append(("R", y, a)); y += rh
    H = y
    svg = [f'<svg viewBox="0 -26 {W} {H+52}" class=rchart role=img aria-label="Rates by company, B2B-equivalent PLN per hour">']
    k = 0
    for it in rows_y:
        if it[0] == "R":
            if k % 2 == 0: svg.append(f'<rect x=0 y={it[1]} width={W} height={rh} fill="var(--band)"/>')
            k += 1
    for v in range(0, top + 1, 50):
        svg.append(f'<line x1={X(v):.1f} x2={X(v):.1f} y1=0 y2={H} stroke="var(--grid)"/><text x={X(v):.1f} y={H+20} text-anchor=middle class=rax>{v}</text>')
    for v, lab, anc, dx in rate_refs():
        svg.append(f'<line x1={X(v):.1f} x2={X(v):.1f} y1=-8 y2={H} stroke="var(--text-primary)" stroke-dasharray="4 4" stroke-width="1.5" opacity="0.55"/><text x={X(v)+dx:.1f} y=-10 text-anchor={anc} class=rref>{lab}</text>')
    for it in rows_y:
        if it[0] == "H":
            svg.append(f'<text x=8 y={it[1]+GH-10} class=rgh>{it[2]}</text>'); continue
        _, top_y, a = it
        r = a["rate"]; lo, hi = rate_eq(r); y = top_y + rh / 2; c = COL[grp(a)]; asked = r.get("by") == "asked"
        name = r.get("label") or a["company"].split(" (")[0]; name = name if len(name) <= 26 else name[:25] + "…"
        tip = (f'<b>{E(a["company"])}</b><br>{E(a["role"])}<br>{E(r["text"])}<br>{r.get("contract","?")} · named by {"you" if asked else "them"} · source {E(r.get("src",""))}'
               f'<br>≈ {lo:.0f}{"–%.0f" % hi if hi - lo > 1 else ""} PLN/h B2B-equiv. · ≈ {r["pln_month"]/1000:.1f}k PLN/month<br>Outcome: {E(a["_st"])}')
        cls = "rl" if grp(a) != "closed" else "rl dim"
        svg.append(f'<text x={L-12} y={y+5:.1f} text-anchor=end class="{cls}">{E(name)}</text>')
        if hi - lo > 1:
            if asked: svg.append(f'<rect x={X(lo):.1f} y={y-6:.1f} width={X(hi)-X(lo):.1f} height=12 rx=6 fill="var(--surface-1)" stroke="{c}" stroke-width="2.5"/>')
            else: svg.append(f'<rect x={X(lo):.1f} y={y-6:.1f} width={X(hi)-X(lo):.1f} height=12 rx=6 fill="{c}"/>')
        else:
            svg.append(f'<circle cx={X(lo):.1f} cy={y:.1f} r=7 fill="{"var(--surface-1)" if asked else c}" stroke="{c}" stroke-width="3"/>')
        svg.append(f'<text x={W-RW+14} y={y+5:.1f} class="{cls} rv">{lo:.0f}{"–%.0f" % hi if hi - lo > 1 else ""}</text>')
        svg.append(f'<rect x=0 y={top_y} width={W} height={rh} fill=transparent class=hit data-tip="{E(tip)}"/>')
    svg.append('</svg>')
    legend = "".join(f'<span class=lg><i style="background:{COL[k]}"></i>{lab}</span>' for k, lab in (("signed","Signed"),("open","Still open"),("closed","Closed / no outcome")))
    legend += '<span class=lg><i style="background:transparent;border:2px solid var(--text-secondary);border-radius:50%"></i>Hollow = your ask, not their number</span>'
    theirs = [sum(rate_eq(a["rate"])) / 2 for a in rated if a["rate"].get("by") != "asked"]
    b2b = [sum(rate_eq(a["rate"])) / 2 for a in rated if a["rate"].get("by") != "asked" and a["rate"].get("contract") == "B2B" and a["rate"].get("where","PL") == "PL"]
    m = lambda xs: f"{median(xs):.0f}" if xs else "-"
    rows = ""
    for a in rated:
        r = a["rate"]; lo, hi = rate_eq(r)
        rows += (f'<tr><td><b>{E(a["company"])}</b><div class="small mut">{E(a["role"])}</div></td><td>{E(r["text"])}</td><td>{E(r.get("contract","?"))}'
                 f'{"" if r.get("where","PL") == "PL" else " · " + E(r["where"])}</td><td>{"you" if r.get("by") == "asked" else "them"}</td>'
                 f'<td class=num>{lo:.0f}{"–%.0f" % hi if hi - lo > 1 else ""}</td><td class=num>{r["pln_month"]/1000:.1f}k</td><td><span class="pill {a["_st"]}">{E(a["_st"])}</span></td><td class="small mut">{E(r.get("src",""))}</td></tr>')
    return f"""
<div class=panel style="margin-top:14px"><div class=chhead><b>Rates by company <span class=hint>B2B-equivalent PLN per hour · hover a row for what was said</span></b><span class=legend>{legend}</span></div>
<div class="small mut" style="margin:4px 0 8px">{len(rated)} processes with a number · median their side, all: <b>{m(theirs)} PLN/h</b> · median their side, Polish B2B only: <b>{m(b2b)} PLN/h</b></div>
{"".join(svg)}
<p class="small mut">Employment (UoP) gross is multiplied by 1.2 to compare with B2B net; 160 h a month, 8 h a day; EUR 4.45, USD 4.10, CHF 4.77 PLN (NBP, 10 Dec 2026). Swiss/Dutch numbers aren't adjusted for cost of living.</p>
<details style="margin-top:6px"><summary style="cursor:pointer"><b>All rates</b> <span class=mut>{len(rated)}</span></summary>
<table class=procs style="margin-top:8px"><thead><tr><th>Company / role</th><th>What was said</th><th>Contract</th><th>Named by</th><th>≈ PLN/h</th><th>≈ /month</th><th>Outcome</th><th>Source</th></tr></thead><tbody>{rows}</tbody></table></details></div>
"""

def where_html(apps):
    rows = [a for a in apps if a.get("where") and a["_st"] in ("accepted","offer","interview","screen")]
    if not rows: return ""
    rank = {"accepted":0,"offer":1,"interview":2,"screen":3}
    rows.sort(key=lambda a: (rank[a["_st"]], a["where"].get("chase") or "9999"))
    today = TODAY.isoformat(); out = ""
    for a in rows:
        w = a["where"]; ld = w.get("last_date","")
        quiet = (TODAY - d(ld)).days if d(ld) else None
        qtxt = "" if quiet is None else ("today" if quiet == 0 else f"{quiet}d ago")
        ch = w.get("chase","")
        chip = "" if not ch else (f'<span class="wchip due">chase {"today" if ch == today else "overdue " + ch[5:]}</span>' if ch <= today else f'<span class="wchip">{dt.date.fromisoformat(ch):%a %d %b}</span>')
        out += (f'<tr><td><b>{E(a["company"].split(" (")[0])}</b><div class="small mut">{E(a["role"])}</div><span class="pill {a["_st"]}">{E(a["_st"])}</span></td>'
                f'<td><div class=wlast><span class=wdate>{E(ld or "-")}</span> <span class="wsrc">{E(w.get("src",""))}</span> <span class="mut small">{qtxt}</span></div>{E(w.get("last",""))}</td>'
                f'<td><b>{E(w.get("waiting",""))}</b><div class="small mut">from: {E(w.get("owner",""))}</div></td>'
                f'<td>{chip}<div class=small style="margin-top:4px">{E(a.get("next_action",""))}</div></td></tr>')
    return f"""<div class=panel style="margin:14px 0"><div class=chhead><b>Where things stand</b> <span class=hint>open cases · last update from Gmail / Wispr · what we're waiting for</span></div>
<table class=where style="margin-top:8px"><thead><tr><th style="width:20%">Case</th><th style="width:32%">Last update</th><th style="width:26%">Waiting for</th><th>Chase / next step</th></tr></thead><tbody>{out}</tbody></table></div>"""

def stats_html(apps):
    n = len(apps)
    cat = lambda a: "progressed" if reached(a) else ("rejected" if a["_st"] == "rejected" else ("withdrawn" if a["_st"] == "withdrawn" else "noreply"))
    for a in apps: a["_cat"] = cat(a)
    # ---- weekly stacked bars (SVG) ----
    wk = {}
    for a in apps:
        ap = d(a.get("applied_date",""))
        if not ap: continue
        w = ap - dt.timedelta(days=ap.weekday())
        wk.setdefault(w, {"progressed":0,"rejected":0,"noreply":0,"withdrawn":0})[a["_cat"]] += 1
    weeks = []
    if wk:
        w = min(wk)
        while w <= TODAY: weeks.append(w); w += dt.timedelta(days=7)
    SER = [("progressed","Reached screen or later","var(--s-interview)"),("rejected","Rejected","var(--s-rejected)"),("noreply","No reply yet","var(--s-ghosted)"),("withdrawn","Withdrawn","var(--s-withdrawn)")]
    mx = max([sum(wk.get(w, {}).values()) for w in weeks] + [1])
    step = 5 if mx <= 30 else 10; top = ((mx + step - 1) // step) * step
    W, H, L, B = 900, 220, 30, 22; bw = (W - L) / max(len(weeks), 1)
    svg = [f'<svg viewBox="0 -10 {W} {H+B+10}" class=wkchart role=img aria-label="Applications per week by outcome">']
    for v in range(0, top + 1, step):
        y = H - H * v / top
        svg.append(f'<line x1={L} x2={W} y1={y:.1f} y2={y:.1f} stroke="var(--grid)"/><text x={L-6} y={y+4:.1f} text-anchor=end class=ax>{v}</text>')
    for i, w in enumerate(weeks):
        c = wk.get(w, {}); x = L + i * bw + 1; y = H; tot = sum(c.values())
        tip = f"<b>Week of {w:%d %b}</b><br>{tot} applications" + "".join(f"<br>{lab}: {c.get(k,0)}" for k, lab, _ in SER if c.get(k))
        segs = [(k, col) for k, _, col in SER if c.get(k)]
        for j, (k, col) in enumerate(segs):
            h = H * c[k] / top; y -= h
            last = j == len(segs) - 1
            r = ' rx="3"' if last and h > 6 else ''
            svg.append(f'<rect x={x:.1f} y={y:.1f} width={max(bw-3,1):.1f} height={max(h-(2 if not last else 0),0.5):.1f} fill="{col}"{r}/>')
        svg.append(f'<rect x={x-1:.1f} y=0 width={bw:.1f} height={H} fill=transparent data-tip="{E(tip)}"/>')
        if w.day <= 7: svg.append(f'<text x={x:.1f} y={H+16} class=ax>{w:%b}</text>')
    svg.append('</svg>')
    legend = "".join(f'<span class=lg><i style="background:{col}"></i>{lab}</span>' for _, lab, col in SER)
    # ---- outcome split ----
    oc = {k: sum(1 for a in apps if a["_cat"] == k) for k, _, _ in SER}
    split = "".join(f'<div style="flex:{oc[k]};background:{col}" data-tip="{E(lab)}: {oc[k]} ({100*oc[k]/max(n,1):.0f}%)"></div>' for k, lab, col in SER if oc[k])
    # ---- timing ----
    fr = [x for x in (first_reply(a) for a in apps) if x is not None]
    rj = [first_reply(a) for a in apps if a["_st"] == "rejected" and first_reply(a) is not None]
    pg = [first_reply(a) for a in apps if reached(a) and first_reply(a) is not None]
    fmt = lambda v: "-" if v is None else (f"{v:.0f} day" if round(v) == 1 else f"{v:.0f} days")
    # ---- channels ----
    ch = {}
    for a in apps:
        c = a.get("channel") or "unknown"
        c = {"LinkedIn Easy Apply":"LinkedIn Easy Apply","LinkedIn":"LinkedIn (other)","portal":"Company site / ATS","company portal":"Company site / ATS","recruiter":"Recruiter / inbound","referral":"Referral","Just Join":"Job board (Just Join IT)","unknown":"Unknown"}.get(c, c)
        t = ch.setdefault(c, [0,0,0,0]); t[0] += 1
        t[1] += a["_cat"] != "noreply" and a["_cat"] != "withdrawn"; t[2] += reached(a); t[3] += a["_st"] in ("offer","accepted")
    pct = lambda x, y: f"{100*x/y:.0f}%" if y else "-"
    chrows = "".join(f'<tr><td>{E(k)}</td><td class=num>{v[0]}</td><td class=num>{pct(v[1],v[0])}</td><td class=num>{pct(v[2],v[0])}</td><td class=num>{v[3]}</td></tr>' for k, v in sorted(ch.items(), key=lambda kv: -kv[1][0]))
    # ---- months ----
    mo = {}
    for a in apps:
        m = (a.get("applied_date") or "")[:7]
        if m: t = mo.setdefault(m, [0,0,0]); t[0] += 1; t[1] += reached(a); t[2] += a["_st"] == "rejected"
    morows = "".join(f'<tr><td>{dt.date.fromisoformat(m+"-01"):%b %Y}</td><td class=num>{v[0]}</td><td class=num>{v[1]}</td><td class=num>{v[2]}</td></tr>' for m, v in sorted(mo.items()))
    # ---- processes that got somewhere ----
    proc = sorted([a for a in apps if reached(a)], key=lambda a: (a["_st"] not in ("accepted","offer","interview","screen"), a.get("last_event_date","")), reverse=False)
    proc = sorted(proc, key=lambda a: a.get("last_event_date",""), reverse=True)
    prow = ""
    for a in proc:
        stg = "interview" if any(e["type"] == "interview" for e in a["events"]) or a.get("reached") == "interview" or a["_st"] in ("interview","offer","accepted") else "screen"
        out = {"accepted":"Signed","offer":"Offer","interview":"In process","screen":"In process","rejected":"Rejected","withdrawn":"Withdrawn"}.get(a["_st"], "No outcome")
        prow += (f'<tr><td><b>{E(a["company"])}</b><div class="small mut">{E(a["role"])}</div></td><td>{E(a.get("applied_date",""))}</td>'
                 f'<td>{stg}</td><td><span class="pill {a["_st"]}">{out}</span></td><td class=small>{E(a.get("last_event_date",""))}</td></tr>')
    return f"""
<h2>Statistics <span class=hint>everything since {min((a.get("applied_date") or "9") for a in apps)} · hover the charts for numbers</span></h2>
<div class=panel><div class=chhead><b>Applications per week</b><span class=legend>{legend}</span></div>{"".join(svg)}
<div class=split>{split}</div><div class="small mut" style="margin-top:6px">Overall: {" · ".join(f"{lab} {oc[k]} ({100*oc[k]/max(n,1):.0f}%)" for k, lab, _ in SER if oc[k])}</div></div>
<div class=grid3 style="margin-top:14px">
 <div class=panel><b>Response time</b><table style="margin-top:8px"><tbody>
  <tr><td>Median time to any reply</td><td class=num>{fmt(median(fr))}</td></tr>
  <tr><td>Median time to rejection</td><td class=num>{fmt(median(rj))}</td></tr>
  <tr><td>Median time to a screen / interview</td><td class=num>{fmt(median(pg))}</td></tr>
  <tr><td>Never replied</td><td class=num>{oc["noreply"]} of {n}</td></tr></tbody></table>
  <p class="small mut">Counted from the application date to the first email that wasn't an automatic confirmation.</p></div>
 <div class=panel><b>By channel</b><table style="margin-top:8px"><thead><tr><th>Channel</th><th>Apps</th><th>Reply</th><th>Screen+</th><th>Offers</th></tr></thead><tbody>{chrows}</tbody></table></div>
 <div class=panel><b>By month</b><table style="margin-top:8px"><thead><tr><th>Month</th><th>Apps</th><th>Screen+</th><th>Rejected</th></tr></thead><tbody>{morows}</tbody></table></div>
</div>
{rates_html(apps)}
<details class=panel style="margin-top:14px" open><summary style="cursor:pointer"><b>Processes that got past the CV stage</b> <span class=mut>{len(proc)}</span></summary>
<table class=procs style="margin-top:8px"><thead><tr><th>Company / role</th><th>Applied</th><th>Furthest stage</th><th>Outcome</th><th>Last event</th></tr></thead><tbody>{prow}</tbody></table></details>
"""

def conf_bars(c):
    n = {"high":3,"medium":2,"low":1}.get((c or "").lower(), 0)
    if not n: return ""
    return '<span class=conf>' + "".join(f'<b class="{"on" if i < n else ""}"></b>' for i in range(3)) + f'</span>{E(c)} confidence'

def main():
    data = json.load(open(J)); apps = data["applications"]
    for a in apps: a["_st"], a["_due"], a["_next"], a["_age"], a["_ch"] = derive(a)
    norm_rates(apps)
    n = len(apps); cnt = {s: sum(1 for a in apps if a["_st"] == s) for s in ORDER}
    today = TODAY.isoformat()
    isdue = lambda a: a["_due"] and a["_due"] <= today and a["_st"] not in CLOSED + DONE
    resp = sum(1 for a in apps if any(e["type"] in ("screen","interview","offer","rejected","invite","recruiter") for e in a["events"]) or a["_st"] in ("screen","interview","offer","accepted","rejected") or a.get("reached"))
    prog = sum(1 for a in apps if a["_st"] in ACTIVE)
    pct = lambda x, y: ("%d%%" % round(100 * x / y)) if y else "-"
    exp_offers = sum(a["_ch"] for a in apps if a["_st"] not in CLOSED + DONE) / 100
    p_any = 1.0
    for a in apps:
        if a["_st"] not in CLOSED + DONE: p_any *= (1 - a["_ch"] / 100)
    p_any = 1 - p_any
    due_n = sum(1 for a in apps if isdue(a))
    interviewed = sum(1 for a in apps if a["_st"] in ("interview","offer","accepted") or a.get("reached") == "interview" or any(e["type"] == "interview" for e in a["events"]))

    # ---------- pipeline cards ----------
    pipe = sorted([a for a in apps if a["_st"] in ACTIVE or (a["_ch"] >= 10 and a["_st"] not in CLOSED)], key=lambda a: (-a["_ch"], a["company"]))
    cards = ""
    for a in pipe:
        r = a.get("rate") or {}
        rate = E(r.get("text","")) or '<span class=mut>not discussed</span>'
        if r.get("pln_month"): rate += f' <span class=mut>≈ {fmt_pln(r["pln_month"])} PLN/mo{(" · " + E(r["basis"])) if r.get("basis") else ""}</span>'
        due = f' <span class=due-chip>due {E(a["_due"])}</span>' if isdue(a) else (f' <span class="mut small">by {E(a["_due"])}</span>' if a["_due"] else "")
        last = a["events"][-1] if a["events"] else {}
        links = " · ".join(x for x in [link("file://" + a["cv_path"], "CV") if a.get("cv_path") else "", link(a.get("posting_url",""), "posting")] if x)
        cards += f"""<div class="card{' overdue' if isdue(a) else ''}">
 <div class=top><div><div class=co>{E(a["company"])}</div><div class=role>{E(a["role"])}</div></div>
 <div class=chance><div class=pct>{a["_ch"]}%</div><div class=cf>offer chance</div></div></div>
 <div class=meter><i style="width:{a['_ch']}%"></i></div>
 <div><span class="pill {a['_st']}">{a['_st']}</span> <span class="small mut" style="margin-left:6px">{conf_bars(a.get('confidence'))}</span></div>
 <dl class=kv><dt>Rate</dt><dd>{rate}</dd>
 <dt>Why</dt><dd>{E(a.get("chance_note","")) or '<span class=mut>-</span>'}</dd>
 <dt>Next</dt><dd>{E(a["_next"]) or '<span class=mut>-</span>'}{due}</dd>
 <dt>Last</dt><dd class=small>{E(last.get("date",""))} · {E(last.get("note",""))}</dd>
 {f'<dt>Links</dt><dd>{links}</dd>' if links else ''}</dl></div>"""

    # ---------- rate chart ----------
    rated = sorted([a for a in apps if (a.get("rate") or {}).get("pln_month") and a["_st"] not in CLOSED], key=lambda a: -a["rate"]["pln_month"])
    mx = max([a["rate"]["pln_month"] for a in rated] + [1])
    step = 10000; top = ((int(mx) + step - 1) // step) * step
    bars = ""
    for a in rated:
        r = a["rate"]; w = 100 * r["pln_month"] / top
        t = f'<b>{E(a["company"])}</b><br>{E(r.get("text",""))}<br>≈ {r["pln_month"]:,} PLN/mo ({E(r.get("basis",""))})<br>Offer chance {a["_ch"]}% · {E(a["_st"])}'.replace(",", " ")
        bars += f'<div class=hbar data-tip="{E(t)}"><div class=lab>{E(a["company"].split(" (")[0])}</div><div class=track><div class=fill style="width:{w:.1f}%"></div></div><div class=val>{fmt_pln(r["pln_month"])} · {a["_ch"]}%</div></div>'
    ticks = "".join(f"<span>{v//1000}k</span>" for v in range(0, top + 1, step))
    ratechart = f'{bars}<div class=axis><div></div><div class=ticks>{ticks}</div><div></div></div>' if rated else '<p class=mut>No rates recorded yet.</p>'

    # ---------- funnel ----------
    funnel = [("Applied", n), ("Any reply", resp), ("Screen+", prog + sum(1 for a in apps if a["_st"] == "rejected" and any(e["type"] in ("screen","interview") for e in a["events"]))), ("Interview+", interviewed), ("Offer", cnt["offer"] + cnt["accepted"])]
    fun = ""; cols = ["--f1","--f2","--f3","--f4","--f5"]; prev = None
    for (k, v), c in zip(funnel, cols):
        conv = f"{pct(v, prev)} of prev" if prev else ""
        fun += f'<div class=row data-tip="{E(k)}: {v} ({pct(v, n)} of all)"><div>{k}</div><div><div class=b style="width:{max(3, 100*v/max(n,1)):.1f}%;background:var({c})">{v}</div></div><div class=cv>{conv}</div></div>'
        prev = v

    types = {}
    for a in apps:
        t = types.setdefault(rtype(a["role"]), [0, 0, 0]); t[0] += 1
        t[1] += a["_st"] in ("screen","interview","offer","accepted","rejected"); t[2] += a["_st"] in ACTIVE
    tt = "".join(f"<tr><td>{k}</td><td class=num>{v[0]}</td><td class=num>{pct(v[1], v[0])}</td><td class=num>{pct(v[2], v[0])}</td></tr>" for k, v in sorted(types.items(), key=lambda x: -x[1][0]))

    # ---------- long-term watchlist (still tracked after accepting a contract) ----------
    watch = sorted([a for a in apps if a.get("long_term") and a["_st"] not in CLOSED + DONE], key=lambda a: (-a["_ch"], a["company"]))
    watchhtml = ""
    if watch:
        wr = "".join(f'<tr><td><b>{E(a["company"])}</b><div class="small mut">{E(a["role"])}</div></td><td><span class="pill {a["_st"]}">{a["_st"]}</span></td>'
                     f'<td class=num>{a["_ch"]}%</td><td>{E(a["_next"])}</td><td class=small>{E((a["events"][-1] if a["events"] else {}).get("date",""))}</td></tr>' for a in watch)
        watchhtml = (f'<div class=panel style="margin-top:12px"><div style="margin-bottom:8px"><span class="pill interview">Long-term watchlist</span> '
                     f'<span class="small mut">permanent roles worth keeping alive alongside the current contract</span></div>'
                     f'<table class=grp><thead><tr><th>Company / role</th><th>Status</th><th>Chance</th><th>Next action</th><th>Last</th></tr></thead><tbody>{wr}</tbody></table></div>')

    # ---------- grouped list (one table per status) ----------
    GROUPS = [("accepted","Accepted / signed",("accepted",)),("offer","Offers",("offer",)),("interview","Interviewing",("interview",)),("screen","Screening",("screen",)),
              ("applied","Applied, waiting",("applied","ack")),("ghosted","No reply (21+ days)",("ghosted",)),
              ("rejected","Rejected",("rejected",)),("withdrawn","Withdrawn",("withdrawn",))]
    def row(a):
        r = a.get("rate") or {}
        links = " ".join(x for x in [link("file://" + a["cv_path"], "CV") if a.get("cv_path") else "", link(a.get("posting_url",""), "posting")] if x)
        last = a["events"][-1] if a["events"] else {}
        due = f'<span class=due-chip>{E(a["_due"])}</span>' if isdue(a) else E(a["_due"])
        why = f'<div class="small mut">{E(a["chance_note"])}</div>' if a.get("chance_note") else ""
        lt = '<span class=lt>long-term</span>' if a.get("long_term") else ""
        return (f'<tr><td><b>{E(a["company"])}</b>{lt}<div class="small mut">{E(a["role"])}</div></td>'
                f'<td class=num>{a["_ch"]}%</td><td>{E(r.get("text","")) or "<span class=mut>-</span>"}</td>'
                f'<td style="white-space:nowrap">{E(a.get("applied_date",""))}{"~" if a.get("applied_approx") else ""}</td>'
                f'<td>{E(a["_next"])}{why}</td><td style="white-space:nowrap">{due}</td>'
                f'<td class=small>{E(last.get("date",""))}<br>{E(last.get("note",""))}</td><td>{links}</td></tr>')
    head = "<thead><tr><th>Company / role</th><th>Chance</th><th>Rate</th><th>Applied</th><th>Next action</th><th>Due</th><th>Last event</th><th>Links</th></tr></thead>"
    lists = ""
    for key, title, sts in GROUPS:
        g = sorted([a for a in apps if a["_st"] in sts], key=lambda a: (-a["_ch"], a["_due"] or "9999", a.get("applied_date","")))
        if not g: continue
        body = f'<table class=grp>{head}<tbody>{"".join(row(a) for a in g)}</tbody></table>'
        h = f'<span class="pill {key}">{title}</span> <span class=mut>{len(g)}</span>'
        if key in ("ghosted","rejected","withdrawn"):
            lists += f'<details class=panel style="margin-top:12px"><summary style="cursor:pointer">{h} <span class="small mut">(click to expand)</span></summary>{body}</details>'
        else:
            lists += f'<div class=panel style="margin-top:12px"><div style="margin-bottom:8px">{h}</div>{body}</div>'

    def _latest(pat):
        rep = os.path.dirname(OUT)
        fs = [f for f in glob.glob(os.path.join(rep, pat)) if "relocation" not in f or "relocation" in pat]
        return os.path.basename(max(fs, key=os.path.getmtime)) if fs else ""
    _links = [("Today's digest", _latest("20??-??-??*.html")), ("Relocation digest", _latest("20??-??-??-relocation*.html")),
              ("Run status", "status.html"), ("Ready to apply", "ready-to-apply.html"), ("Open questions", "open-questions.html")]
    NAV = "".join(f"<a href='{E(h)}'>{E(t)}</a>" for t, h in _links if h and os.path.exists(os.path.join(os.path.dirname(OUT), h)))

    fbtns = "".join(f'<button class="fbtn{" on" if k == "open" else ""}" data-f="{k}">{lab}</button>' for k, lab in
                    [("open","Open"),("all","All"),("accepted","Accepted"),("offer","Offer"),("interview","Interview"),("screen","Screen"),("applied","Applied"),("ghosted","Ghosted"),("rejected","Rejected")])
    doc = f"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Applications</title><style>{CSS}</style></head>
<body><div class=viz-root>
<header><div><h1>Job applications</h1><div class=sub>As of {TODAY:%a %d %b %Y} · Gmail + Wispr last checked <b>{E(data.get("last_checked_at") or data.get("last_scan",""))}</b>{(" (" + E(data["check_log"][-1]["by"]) + ")") if data.get("check_log") else ""} · {n} tracked</div></div><nav>{NAV}</nav></header>
<div class=tiles>
 <div class="tile hl"><div class=v>{cnt["accepted"]}</div><div class=l>signed / accepted</div></div>
 <div class=tile><div class=v>{cnt["offer"]}</div><div class=l>offers on the table</div></div>
 <div class=tile><div class=v>{prog}</div><div class=l>active (screen → offer)</div></div>
 <div class=tile><div class=v>{sum(1 for a in apps if reached(a))}</div><div class=l>got past the CV stage ({pct(sum(1 for a in apps if reached(a)), n)})</div></div>
 <div class=tile><div class=v>{cnt["rejected"]}</div><div class=l>rejected</div></div>
 <div class=tile><div class=v>{due_n}</div><div class=l>follow-ups due</div></div>
 <div class=tile><div class=v>{pct(resp, n)}</div><div class=l>got any reply</div></div>
 <div class=tile><div class=v>{n}</div><div class=l>applications tracked</div></div>
</div>
{where_html(apps)}
{stats_html(apps)}
<h2>All applications by status <span class=hint>sorted by offer chance · amber date = follow-up due · chances are estimates</span></h2>
<div class=toolbar><input id=q placeholder="Search company, role, note…"><span id=cnt class="mut small"></span></div>
{watchhtml}{lists}
<p class="mut small">~ = applied date approximate. Default chances when not set: applied 3%, screen 12%, interview 25%, offer 60%.</p>
<div class=grid2 style="margin-top:14px">
 <div class=panel><h2 style="margin-top:0">Monthly equivalent by opportunity <span class=hint>PLN, approx. · hover for basis · label = monthly · offer chance</span></h2>{ratechart}
 <p class="mut small">Open processes only. B2B-equivalent: employment gross ×1.2; EUR 4.45, USD 4.10, CHF 4.77 PLN (NBP, 10 Dec 2026); 160 h a month.</p></div>
 <div class=panel><h2 style="margin-top:0">Funnel</h2><div class=funnel>{fun}</div>
 <h2>By role type</h2><table><thead><tr><th>Type</th><th>Apps</th><th>Reply</th><th>Active</th></tr></thead><tbody>{tt}</tbody></table></div>
</div>
</div><div id=tip></div><script>{JS}</script></body></html>"""
    open(OUT, "w").write(doc)
    for a in apps:
        a["follow_up_due"] = a["_due"]
        for k in ("_st","_due","_next","_age","_ch"): a.pop(k, None)
    json.dump(data, open(J, "w"), indent=1, ensure_ascii=False)
    merge_profile(apps)
    print(f"{n} applications; {cnt}; response {pct(resp,n)}; due {due_n}; expected offers {exp_offers:.1f} -> {OUT}")
    if "--no-open" not in sys.argv: subprocess.run(["open", OUT])

def merge_profile(apps):
    p = PROFILE; t = open(p).read()
    m = re.search(r"(## Already applied\n)((?:- .*\n?)*)", t)
    if not m: return
    have = {l[2:].strip().lower() for l in m.group(2).splitlines() if l.startswith("- ")}
    new = []
    for a in apps:
        c = a["company"]
        if c.startswith("Unknown") or c.lower() in have or any(c.lower().split(" (")[0].split(" /")[0] == h.split(" (")[0] for h in have): continue
        have.add(c.lower()); new.append(c)
    if new:
        body = m.group(2).rstrip("\n") + "\n" + "".join(f"- {c}\n" for c in new)
        open(p, "w").write(t[:m.start(2)] + body + t[m.end(2):])
        print("profile.md: added", new)

if __name__ == "__main__": main()
