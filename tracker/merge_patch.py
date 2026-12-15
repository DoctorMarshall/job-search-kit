#!/usr/bin/env python3
"""merge_patch.py patch.json : merges a Haiku/Sonnet-produced patch into applications.json, then runs tracker.py.
Patch: {"scan_through":"YYYY-MM-DD","new":[<application records>],"updates":[{"company","role"(optional substring),"status"?,"next_action"?,"event":{date,type,source,ref,note}}]}"""
import json, sys, os, subprocess, datetime as dt
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from jobkit import path
J = os.path.join(path("TRACKER_DATA"), "applications.json")
ST = {"applied","ack","screen","interview","offer","accepted","rejected","ghosted","withdrawn"}
RANK = {s: i for i, s in enumerate(["applied","ack","screen","interview","offer","accepted"])}
raw = open(sys.argv[1]).read(); raw = raw[raw.find("{"):raw.rfind("}") + 1]
p = json.loads(raw); data = json.load(open(J)); apps = data["applications"]
def find(c, r=""):
    m = [a for a in apps if a["company"].lower() == c.lower() or c.lower() in a["company"].lower()]
    if r: m = [a for a in m if r.lower() in a["role"].lower()] or m
    return m
def clean(e): return {"date": e.get("date",""), "type": e.get("type","note"), "source": e.get("source","gmail"), "ref": e.get("ref",""), "note": str(e.get("note",""))[:120]}
added = upd = 0
for n in p.get("new", []):
    if n.get("status") not in ST or not n.get("company"): continue
    ex = find(n["company"], n.get("role",""))
    if ex and ex[0]["role"].lower() == n.get("role","").lower(): continue
    n.setdefault("events", []); n["events"] = [clean(e) for e in n["events"]]
    for k, v in {"channel":"unknown","cv_path":None,"posting_url":"","next_action":"","follow_up_due":"","applied_date":"","last_event_date":n.get("applied_date","")}.items(): n.setdefault(k, v)
    apps.append(n); added += 1
for u in p.get("updates", []):
    m = find(u.get("company",""), u.get("role",""))
    if not m: continue
    a = m[0]; ev = u.get("event")
    if ev:
        ev = clean(ev)
        if any(x["ref"] == ev["ref"] and x["type"] == ev["type"] for x in a["events"] if ev["ref"]): continue
        a["events"].append(ev); a["last_event_date"] = max(a["last_event_date"], ev["date"])
    s = u.get("status")
    if a["status"] == "accepted" and s != "withdrawn": s = None  # signed deals only change by hand
    if s in ST and (s in ("rejected","withdrawn","ghosted") or RANK.get(s, 0) >= RANK.get(a["status"], 0) or a["status"] in ("ghosted",)): a["status"] = s
    if u.get("next_action"): a["next_action"] = u["next_action"]
    upd += 1
data["last_scan"] = p.get("scan_through") or dt.date.today().isoformat()
now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
data["last_checked_at"] = now  # when Gmail + Wispr were last checked (local time)
data.setdefault("check_log", []).append({"at": now, "by": "update.sh scan", "note": f"+{added} new, {upd} updates"})
data["check_log"] = data["check_log"][-30:]
json.dump(data, open(J, "w"), indent=1, ensure_ascii=False)
print(f"merged: +{added} new, {upd} updates, last_scan={data['last_scan']}")
subprocess.run([sys.executable, os.path.join(HERE, "tracker.py")])
