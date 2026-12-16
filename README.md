# job-search-kit

> **Setting this up with an AI agent?** Point it at [`AGENTS.md`](AGENTS.md): a step-by-step install, interview
> and verification guide. Quick check: `python3 setup/doctor.py`.

Local tools for a job search: a daily job digest, an application tracker, a tailored-CV generator and
agent prompts that tie them together with Claude Code. Everything runs on your own Mac. All
**personal data stays out of the repo**: it lives in `personal/` (git-ignored) and in data folders
that `personal/jobkit_settings.py` points to.

## What is in here

| Part | Files | What it does |
|---|---|---|
| **Daily digest** | `digest/jobs.py` | Fetches ~25 public job sources (Just Join IT, No Fluff Jobs, Bulldogjob, LinkedIn guest search, Remotive, Himalayas, RemoteOK, WWR, Jobicy, Working Nomads, Arbeitnow, EU Remote Jobs, crypto jobs, Indeed via JobSpy, Wellfound, Postkilo, Swiss/German dev boards, ECB, KPMG, company ATS watchlist). Filters by title, seniority, location, required languages, excluded countries and an excluded technology; merges duplicates across boards; drops jobs already seen; rule-scores; one Claude Haiku call grades the shortlist; Claude Sonnet re-checks A grades against the posting text. Writes `reports/<date>.html` (core) and `<date>-relocation.html`, a status page, and links each job to an existing CV folder. Run by launchd at 08:00 (at most once a day, retries partial runs). |
| | `digest/email_alerts.sh` | Reads job-alert emails (pracuj.pl, LinkedIn) through the read-only Gmail connector in `claude -p` and hands the jobs to the digest. |
| | `digest/tabcheck_html.py` | Renders a TAB-CHECK markdown table (graded open browser tabs) as an HTML page. |
| **Tracker** | `tracker/tracker.py` | Builds `reports/applications.html` from `applications.json`: pipeline, funnel, weekly chart, rates by company (B2B-equivalent PLN/h), follow-ups due, expected offers. Keeps the digest's "Already applied" list in `profile.md` in sync. |
| | `tracker/update.sh`, `UPDATE-PROMPT.md`, `merge_patch.py` | Incremental update: `claude -p` (Haiku) scans Gmail + Wispr Flow read-only since the last scan and returns a JSON patch; `merge_patch.py` merges it (status only moves forward, except rejected/ghosted/withdrawn). |
| **CV generator** | `cv/generate_cv.py` | 2-page "Annual Report" CV from `master-profile.yaml` (confirmed facts only) + a per-job `role-analysis.yaml`. Selects and orders bullets, lints (banned phrases, em dashes, never-claim terms), renders with headless Chrome, measures free space per page and trims the lowest-priority bullets until it fits, writes PDF + `generation-report.md`, keeps history. |
| | `cv/design/` | The CV design (CSS + page-measuring script). |
| | `cv/build_letter.py` | Cover-letter template in the same design (copy into the application folder, fill in, run). |
| | `cv/make_digest.py` | Writes `DIGEST.md`: confirmed facts only, compact, for agents. |
| | `cv/role-analysis.schema.yaml` | Documented format of a role analysis. |
| | `cv/launch_batch.sh` | Starts one Sonnet builder agent (Herdr `hc`) for several postings, then one lite review. |
| | `cv/prompts/` | Templates for the batch builder brief, the reviewer agents and the Claude Code `cv-builder` skill. |
| **Interviews** | `interviews/render_prep.py` | Renders interview-prep markdown to HTML and opens it. |
| **Shared** | `jobkit.py` | Loads the personal settings; `python3 jobkit.py path NAME` for shell scripts. |
| **Setup** | `setup/doctor.py` | Checks settings, data folders and tools. |
| | `setup/render_prompts.py` | Fills the prompt templates with your paths and installs them (builder brief, Herdr reviewers, Claude Code skill). |
| | `setup/install_launchd.sh` | Installs the 08:00 digest LaunchAgent (`--uninstall` removes it). |
| | `launchd/jobdigest.plist.template` | macOS schedule for the digest. |

```
                  personal/jobkit_settings.py  (git-ignored: name, paths, search preferences, exclusions, prompt rules)
                               │ jobkit.py
   ┌───────────────────────────┼───────────────────────────────┬──────────────────────────────┐
digest/jobs.py ──► DIGEST_DATA/reports/*.html      tracker/tracker.py ──► reports/applications.html     cv/generate_cv.py
   │  ▲   └─ cache/, state.json, profile.md ◄── keeps "Already applied" in sync ──┘   ▲                   ▲   │
   │  └── digest/email_alerts.sh (Gmail, read-only)       tracker/update.sh (Gmail + Wispr, read-only)    │   └─► CV_ROOT/<Company>/<Role>/
   └── links each job to its CV folder in CV_ROOT ────────────────────────────────────────────────────────┘        CV PDF, letter, report
```

## Personal data: what you must create

Nothing personal is committed. Before anything runs, create your own `personal/` folder:

```sh
cp -r personal.example personal
$EDITOR personal/jobkit_settings.py
```

`personal.example/` is a complete, working sample for a made-up candidate ("Alex Example", Warsaw). Replace it with your own:

| File (in `personal/` unless the path setting moves it) | What to put in it |
|---|---|
| `jobkit_settings.py` | Your name; paths (`DIGEST_DATA`, `TRACKER_DATA`, `CV_ROOT`, `CV_PROFILE_DIR`, `CV_INBOX`, `CV_PHOTO`, `BUILDER_BRIEF`; `~` and paths relative to this file both work); target titles (`TITLE_OK`), keyword weights, search queries and places, watchlist companies, blocked languages, excluded country and technology, the sentences added to the grading prompts, CV employer order, tracker reference rates. |
| `digest/profile.md` | Your job-matching profile in plain text (the grading models read all of it). Keep the `## Already applied` list at the end; the tracker maintains it. |
| `tracker/applications.json` | `{"last_scan": "YYYY-MM-DD", "applications": []}` to start. Statuses: applied, ack, screen, interview, offer, accepted, rejected, ghosted, withdrawn; every event needs a `type`. |
| `cvs/_profile/master-profile.yaml` | Every fact about you, each with an id, `status` (confirmed / linkedin / unconfirmed / banned), tags and source. Only `confirmed` facts ever reach a CV. The sample shows every section the generator needs. |
| `cvs/_profile/RULES-SHORT.md`, `archetypes/*.yaml` | Your style rules and starting role analyses for the agents. |
| `cvs/_profile/photo.jpeg` | Optional CV photo. |
| `cvs/_inbox/BUILDER-BRIEF.md` | Copy of `cv/prompts/BUILDER-BRIEF.md` with the placeholders filled in. |
| `DIGEST_DATA/.claude-token` | Optional: output of `claude setup-token`, so the 08:00 run can call Claude unattended. |

Settings elsewhere: `JOBKIT_SETTINGS=/path/to/jobkit_settings.py` overrides the location (handy for trying the sample:
`JOBKIT_SETTINGS=personal.example/jobkit_settings.py python3 cv/generate_cv.py personal.example/cvs/_profile/archetypes/backend-lead.yaml --out /tmp/cv-test`).

The agent prompt templates in `cv/prompts/` contain placeholders (`<KIT>`, `<CV_ROOT>`, `<CV_PROFILE_DIR>`, `<CV_INBOX>`). Your filled-in
copies (Herdr templates in `~/.config/herdr-core/templates/`, the skill in `~/.claude/skills/cv-builder/`) live outside the repo.

## Requirements

macOS (launchd, `osascript` notifications, `open`), Python 3.9+, Google Chrome (CV rendering; Claude in Chrome for the two
Cloudflare-protected boards), the `claude` CLI logged in (grading, email alerts, tracker scan) with the claude.ai Gmail and
Wispr Flow connectors for the email parts, `pdftotext` for the reviewers, Herdr `hc` for the agent batch.
`pip install -r requirements.txt` into a venv (python-jobspy for Indeed; PyYAML).

## Running

```sh
python3 digest/jobs.py --dry-run              # fetch + filter, print new jobs, no Claude call, nothing saved
python3 digest/jobs.py --no-ai --no-open      # full run with rule scores only
python3 digest/jobs.py --from-cache [DATE]    # rebuild a report from cache (add --regrade to re-run the graders)
python3 digest/jobs.py --only linkedin,justjoin
python3 tracker/tracker.py                    # rebuild the tracker page and open it
tracker/update.sh [--dry] [--model sonnet]    # scan Gmail + Wispr for application updates
python3 cv/generate_cv.py "<CV_ROOT>/<Company>/<Role>/role-analysis.yaml"
python3 cv/make_digest.py
cv/launch_batch.sh <batch> "<Company>/<Role>" ...
```

Schedule the digest with `setup/install_launchd.sh` (template: `launchd/jobdigest.plist.template`).

### Optional OpenRouter grading

The daily digest uses Claude CLI grading by default. To use OpenRouter only for the first
A/B/C/X grading pass, set this in `personal/jobkit_settings.py`:

```python
LLM_PROVIDER = "openrouter"
OPENROUTER_MODEL = "anthropic/claude-haiku-4.5"
```

Set an API key in the environment, not in source control:

```sh
export OPENROUTER_API_KEY="..."
python3 digest/jobs.py --force --no-open
```

When OpenRouter grading is enabled, the candidate profile in `DIGEST_DATA/profile.md` and
the shortlisted job details are sent to OpenRouter and the selected model provider. Use this
option only if you are comfortable sharing that information with those providers.

For a temporary trial without changing personal settings:

```sh
LLM_PROVIDER=openrouter \
OPENROUTER_API_KEY="..." \
OPENROUTER_MODEL="openai/gpt-4o-mini" \
python3 digest/jobs.py --force --no-open
```

PowerShell:

```powershell
$env:LLM_PROVIDER = "openrouter"
$env:OPENROUTER_API_KEY = "..."
$env:OPENROUTER_MODEL = "openai/gpt-4o-mini"
python digest/jobs.py --force --no-open
```

On macOS/Unix, the same shell environment must also be available to launchd for unattended
runs. A missing key or OpenRouter error leaves the existing rule-based grades unchanged.
Verification, Gmail/Wispr tracking, Chrome board loading and Claude CV agents are unchanged
in this provider option.

**Scope:** macOS only. The sources are tuned for a candidate based in Poland / the EU (Polish job boards, EU remote boards, LinkedIn, ECB, KPMG); the global boards work from anywhere.

## Design notes

- **Zero tokens for fetching.** Sources are public JSON/RSS/HTML; Claude is called once for grading and once for verifying the A grades.
- **Never downgrade for missing information.** The verify pass marks unreadable postings "(unverified)" instead of guessing.
- **Hard filters before grading.** Excluded country, excluded technology (unless it is one of several accepted languages)
  and required languages are dropped by code, and repeated as rules in the prompts.
- **Read-only connectors.** Every `claude -p` call that touches Gmail or Wispr allows only search/read tools and denies send,
  draft, label, trash and note edits.
- **Facts are data, CVs are builds.** A CV is a pure function of `master-profile.yaml` + `role-analysis.yaml`; fix sources, regenerate.
