#!/usr/bin/env python3
"""Check that job-search-kit is set up: settings load, data folders exist, tools are installed.
    python3 setup/doctor.py          (uses personal/jobkit_settings.py, or $JOBKIT_SETTINGS)
Exit code 0 = everything required is OK. Prints one line per check."""
import importlib.util, os, shutil, subprocess, sys

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
bad = 0


def check(ok, what, fix="", required=True):
    global bad
    print(("OK   " if ok else ("FAIL " if required else "WARN ")) + what + ("" if ok or not fix else f"  ->  {fix}"))
    if not ok and required:
        bad += 1


from jobkit import S, SETTINGS_FILE, path  # exits with instructions if the settings file is missing
check(True, f"settings: {SETTINGS_FILE}")
check(os.path.abspath(SETTINGS_FILE).startswith(os.path.join(KIT, "personal.example")) is False, "using your own settings, not the sample",
      "cp -r personal.example personal, then edit personal/jobkit_settings.py", required=False)
for name in ("DIGEST_DATA", "TRACKER_DATA", "CV_ROOT", "CV_PROFILE_DIR", "CV_INBOX"):
    check(os.path.isdir(path(name)), f"{name} = {path(name)}", f"mkdir -p '{path(name)}'")
check(os.path.exists(os.path.join(path("DIGEST_DATA"), "profile.md")), "DIGEST_DATA/profile.md (job-matching profile for the graders)", "write it; see personal.example/digest/profile.md")
check(os.path.exists(os.path.join(path("TRACKER_DATA"), "applications.json")), "TRACKER_DATA/applications.json", 'echo \'{"last_scan": "2026-01-01", "applications": []}\' > applications.json')
check(os.path.exists(os.path.join(path("CV_PROFILE_DIR"), "master-profile.yaml")), "CV_PROFILE_DIR/master-profile.yaml", "build it from the candidate's CV; see personal.example/cvs/_profile/")
check(os.path.exists(path("CV_PHOTO")), f"CV_PHOTO = {path('CV_PHOTO')}", "optional: add a photo or leave the circle empty", required=False)
check(os.path.exists(path("BUILDER_BRIEF")), f"BUILDER_BRIEF = {path('BUILDER_BRIEF')}", "python3 setup/render_prompts.py", required=False)
missing = [r for r in S.CV_PAGE1_ROLES + S.CV_PAGE2_ROLES if r not in open(os.path.join(path("CV_PROFILE_DIR"), "master-profile.yaml")).read()] \
    if os.path.exists(os.path.join(path("CV_PROFILE_DIR"), "master-profile.yaml")) else []
check(not missing, "CV_PAGE1_ROLES/CV_PAGE2_ROLES ids exist in master-profile.yaml", f"unknown role ids: {missing}")

check(sys.version_info >= (3, 9), f"python {sys.version.split()[0]} (3.9+)")
check(sys.platform == "darwin", "macOS (launchd, osascript, open)", "the digest scheduling and notifications are macOS-only", required=False)
chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
check(os.path.exists(chrome), "Google Chrome (renders CVs to PDF)", "install Google Chrome")
check(bool(shutil.which("claude")), "claude CLI (grading, email alerts, tracker scan)", "npm i -g @anthropic-ai/claude-code && claude login")
check(bool(shutil.which("pdftotext")), "pdftotext (reviewer agents)", "brew install poppler", required=False)
check(bool(shutil.which("hc")), "Herdr hc (batch builder / reviewer agents)", "only needed for cv/launch_batch.sh", required=False)
check(importlib.util.find_spec("jobspy") is not None, "python-jobspy in this python (Indeed source)", "pip install -r requirements.txt (run the digest with that python)", required=False)
yaml_ok = importlib.util.find_spec("yaml") is not None or os.path.isdir(os.path.join(KIT, "cv", ".pydeps", "yaml"))
check(yaml_ok, "PyYAML (cv tools)", "pip install pyyaml (generate_cv.py also installs it into cv/.pydeps)", required=False)
tok = os.path.join(path("DIGEST_DATA"), ".claude-token")
check(os.path.exists(tok) or bool(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")), "Claude token for unattended launchd runs", f"claude setup-token > '{tok}'", required=False)
print("\nall required checks passed" if not bad else f"\n{bad} required check(s) failed")
sys.exit(1 if bad else 0)
