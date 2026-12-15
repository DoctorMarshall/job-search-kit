#!/usr/bin/env python3
"""Shared settings loader for every job-search-kit tool.

All personal data (name, contact, paths to your data, search preferences, exclusions) lives in
ONE file that is never committed: personal/jobkit_settings.py (copy personal.example/ to personal/
and edit it). Set JOBKIT_SETTINGS=/path/to/jobkit_settings.py to use a file elsewhere.

    from jobkit import S, path        # S = the settings module, path("DIGEST_DATA") = expanded path
    python3 jobkit.py path DIGEST_DATA  # for shell scripts: prints the expanded path
"""
import importlib.util, os, sys

REPO = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.abspath(os.environ.get("JOBKIT_SETTINGS") or os.path.join(REPO, "personal", "jobkit_settings.py"))


def _load():
    if not os.path.exists(SETTINGS_FILE):
        sys.exit(f"job-search-kit: personal settings not found: {SETTINGS_FILE}\n"
                 f"Create them first:  cp -r {os.path.join(REPO, 'personal.example')} {os.path.join(REPO, 'personal')}\n"
                 "then edit personal/jobkit_settings.py (see README.md, 'Personal data').")
    spec = importlib.util.spec_from_file_location("jobkit_settings", SETTINGS_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


S = _load()


def path(name):
    """A path setting: ~ is expanded; a relative path is relative to the settings file's folder."""
    p = os.path.expanduser(getattr(S, name))
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(os.path.dirname(SETTINGS_FILE), p))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "path":
        print(path(sys.argv[2]))
    else:
        sys.exit("usage: jobkit.py path SETTING_NAME")
