#!/usr/bin/env python3
"""Cover letter in the same 'Annual Report' design as the CV.

Template: copy this file into <application folder>/build_letter.py, fill in the four settings below
(FOLDER, ROLE_LINE, STRIP, P), then run it. Name and contact come from the master profile
(person: name, phone, email, linkedin) in CV_PROFILE_DIR; nothing personal is stored in this template.
Writes source/cover_letter.html, "Cover Letter <role> - <name>.pdf" and source/_letter.png (1 page expected).
"""
import datetime, html, os, re, subprocess, sys

KIT = os.environ.get("JOBKIT_REPO") or os.path.expanduser("~/job-search-kit")   # where job-search-kit lives
sys.path.insert(0, KIT)
from jobkit import path  # noqa: E402

# ---- fill these in -------------------------------------------------------------------------------
FOLDER = os.path.dirname(os.path.abspath(__file__))          # the application folder
ROLE = "Engineering Manager"                                 # used in the PDF name
ROLE_LINE = "Engineering Manager · Complex Delivery in Regulated Industries"
CONTACT_LINE2 = "City · remote · Available in 1 week"
STRIP = ("Engineering Manager · Company", "City · " + datetime.date.today().strftime("%-d %B %Y"))
P = [  # four plain paragraphs, no headings (see your RULES-SHORT.md / CV-LEARNINGS.md)
    "First paragraph.",
    "Second paragraph.",
    "Third paragraph.",
    "Fourth paragraph.",
]
# --------------------------------------------------------------------------------------------------

sys.path.insert(0, os.path.join(path("CV_PROFILE_DIR"), ".pydeps"))
sys.path.insert(0, os.path.join(KIT, "cv", ".pydeps"))
import yaml  # noqa: E402
person = yaml.safe_load(open(os.path.join(path("CV_PROFILE_DIR"), "master-profile.yaml"), encoding="utf-8"))["person"]
NAME = person["name"]
CSS = open(os.path.join(KIT, "cv", "design", "annual-report.css")).read()
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
e = html.escape

body = "".join(f"<p>{x}</p>" for x in P)
contact = "".join(f"<span>{e(person[k])}</span>" for k in ("phone", "email", "linkedin") if person.get(k))
page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Cover Letter - {e(NAME)}</title>
<link href="https://fonts.googleapis.com/css2?family=Libre+Caslon+Text:ital,wght@0,400;0,700;1,400&family=Libre+Franklin:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<style>{CSS}
.strip, .foot, .foot span {{ letter-spacing: .3pt !important; }}
.letter p {{ font-size: 10pt; line-height: 1.62; margin: 0 0 3.6mm; }}
.re {{ font-family: 'Libre Caslon Text', serif; font-size: 12pt; color: var(--navy); margin: 7mm 0 6mm; }}
.sig {{ font-family: 'Libre Caslon Text', serif; font-size: 13pt; color: var(--navy); margin-top: 1mm; }}
</style></head><body>
<div class="page"><div class="content letter">
 <div class="head"><div><h1>{e(NAME)}</h1><div class="role">{e(ROLE_LINE)}</div>
  <div class="contact">{contact}</div>
  <div class="contact">{e(CONTACT_LINE2)}</div></div>
  <img class="photo" src="photo1.jpeg" alt=""></div>
 <div class="strip"><span>{e(STRIP[0])}</span><span>{e(STRIP[1])}</span></div>
 <div class="re">Dear Hiring Team,</div>
 {body}
 <p style="margin-top:6mm;margin-bottom:0">Kind regards,</p><div class="sig">{e(NAME)}</div>
</div><div class="foot"><span>{e(NAME)}</span><span>Cover letter</span></div></div>
</body></html>"""
os.makedirs(os.path.join(FOLDER, "source"), exist_ok=True)
src = os.path.join(FOLDER, "source", "cover_letter.html"); open(src, "w").write(page)
photo = os.path.join(FOLDER, "source", "photo1.jpeg")
if not os.path.exists(photo) and os.path.exists(path("CV_PHOTO")):
    import shutil; shutil.copy2(path("CV_PHOTO"), photo)
pdf = os.path.join(FOLDER, f"Cover Letter {ROLE} - {NAME}.pdf")
subprocess.run([CHROME, "--headless", "--disable-gpu", "--virtual-time-budget=8000", "--no-pdf-header-footer", f"--print-to-pdf={pdf}", "file://" + src], capture_output=True)
subprocess.run([CHROME, "--headless", "--disable-gpu", "--virtual-time-budget=8000", "--window-size=794,1123", "--screenshot=" + os.path.join(FOLDER, "source", "_letter.png"), "file://" + src], capture_output=True)
print("pages=", len(re.findall(rb"/Type\s*/Page[^s]", open(pdf, "rb").read())), "em-dash=", "—" in page)
