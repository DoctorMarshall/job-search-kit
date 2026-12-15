# Setting up job-search-kit for a user: guide for an AI coding agent

You are an agent (Claude Code or similar) asked to install this kit for **your** user. Follow these steps in
order. The code is generic: everything about the user goes into `personal/` (git-ignored) and the data folders
it points to. **Never commit anything from `personal/`, and never put the user's data into tracked files.**

## 0. Ground rules (read first)

- **Facts come only from the user.** The CV generator uses only facts with `status: confirmed` in
  `master-profile.yaml`. Mark facts `confirmed` only when the user stated them or a document they gave you says so.
  Everything you inferred is `unconfirmed`, and you ask about it before it reaches a CV.
- **Read-only email and calendar.** `digest/email_alerts.sh` and `tracker/update.sh` call `claude -p` with Gmail/Wispr tools
  restricted to search and read. Keep it that way. Never send, draft, label or delete anything for the user.
- **Never apply for jobs or submit forms for the user.** The kit prepares CVs and letters; the user sends them.
- **Private data stays local.** Don't paste the user's profile into web services, issues or commits.
- **Ask before** installing the launchd job, writing into `~/.claude/skills` or `~/.config`, or storing a Claude token.

## 1. Check the machine

```sh
git clone <this repo> ~/job-search-kit && cd ~/job-search-kit
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp -r personal.example personal
python3 setup/doctor.py        # with the sample settings this should already pass
```

Requirements: macOS (launchd, `osascript`, `open`), Python 3.9+, Google Chrome, the `claude` CLI (logged in).
Optional: `pdftotext` (poppler) for the reviewer agents; the Herdr `hc` CLI for the batch builder and reviewer agents;
the claude.ai **Gmail** and **Wispr Flow** connectors for email alerts and tracker scans.
The digest's sources are tuned for a candidate in **Poland / the EU**: Polish boards (Just Join IT, No Fluff Jobs,
Bulldogjob, pracuj.pl, theprotocol.it), EU remote boards, LinkedIn, the ECB and KPMG. Elsewhere, the global boards still
work; remove the regional ones from `SOURCES` in `digest/jobs.py` to save run time.

## 2. Interview the user, then write `personal/jobkit_settings.py`

Open `personal/jobkit_settings.py` (a working sample for "Alex Example") and replace every value. Ask the user, in one list:

1. Full name as it should appear on CVs; phone, email, LinkedIn URL; city and country; work authorisation.
2. Where they will work: remote only / on-site or hybrid in their city / relocation (where to? any excluded countries?).
3. Target roles and seniority (these become `TITLE_OK`, `LI_QUERIES`, `INDEED_QUERIES`, `CHROME_TITLE_RX`, `KPMG_QUERIES`).
4. Their stack and domains, most important first, plus technologies they will **not** work with (`KEYWORDS` weights,
   `EXCLUDED_TECH_*`).
5. Languages and levels (`BLOCKED_LANGUAGES` = languages they do not speak).
6. Companies to watch (public Lever/Greenhouse/Ashby boards, `WATCHLIST`).
7. Day/hour rate or salary they usually ask (`TRACKER_RATE_REFS`).
8. Where to keep data: defaults are relative to `personal/` (`digest/`, `tracker/`, `cvs/`). Use absolute paths if
   they prefer, e.g. `~/Documents/CVs`. **On macOS, avoid `~/Desktop` and `~/Documents` for `DIGEST_DATA`:** launchd jobs get
   "Operation not permitted" there without Full Disk Access.

Rewrite the four prompt sentences (`GRADE_RELOCATION`, `GRADE_EXCLUSIONS`, `GRADE_LANGUAGE`, `VERIFY_EXCLUSIONS`) in the
same style: plain rules the grading model must follow, each ending with a space. Use "the candidate", not a pronoun,
unless the user tells you theirs.

## 3. Build the user's data

| File | How |
|---|---|
| `DIGEST_DATA/profile.md` | One page of plain text: location and relocation rules, languages, level, experience with years, stack, domains, target roles, hard exclusions. End with `## Already applied` and a `- Company` list (the tracker keeps it in sync). The graders read all of it, so keep it factual. |
| `CV_PROFILE_DIR/master-profile.yaml` | Ask for the user's current CV (PDF/DOCX) and LinkedIn export. Copy the structure of `personal.example/cvs/_profile/master-profile.yaml`: `person`, `ban_patterns`, `employers` → `roles` (ids are yours to choose), `education`, `languages`, `stats` (outcome numbers with caption `labels`), `profile_sentences`, `gap_entries` (the first row on page 1: current job, career break, or the latest role), `facts` (one bullet each, `employer: <role id>`, `weight` 1–5, `tags`), `projects`, `skills`, `capability_presets`. Every item needs a unique `id`, a `status` and a `source`. Set `CV_PAGE1_ROLES` / `CV_PAGE2_ROLES` in the settings to the role ids, newest first. |
| `CV_PROFILE_DIR/RULES-SHORT.md` | The user's style rules and banned claims, short. Agents read it before every CV. |
| `CV_PROFILE_DIR/archetypes/*.yaml` | One starting role analysis per kind of role the user targets (copy `backend-lead.yaml`, see `cv/role-analysis.schema.yaml`). |
| `CV_PHOTO` | Optional square photo. |
| `TRACKER_DATA/applications.json` | `{"last_scan": "<today>", "applications": []}`, or import their existing list (statuses: applied, ack, screen, interview, offer, accepted, rejected, ghosted, withdrawn; every event needs `type`). |

Then delete the sample data you no longer use from `personal/` (the `Alex Example` files).

## 4. Verify

```sh
python3 setup/doctor.py                                   # all required checks pass
python3 cv/make_digest.py                                 # writes DIGEST.md (confirmed facts only)
python3 cv/generate_cv.py "$(python3 jobkit.py path CV_PROFILE_DIR)/archetypes/<one>.yaml" --out /tmp/cv-test
#   exit 0 = 2 pages and lint OK; 1 = does not fit (lower max_bullets / pins); 2 = lint (banned phrase, em dash, never_claim_terms)
.venv/bin/python digest/jobs.py --dry-run --only linkedin,justjoin   # prints new matching jobs, saves nothing, no Claude call
.venv/bin/python digest/jobs.py --no-ai --no-open --force            # one real run with rule scores only
python3 tracker/tracker.py --no-open
```

Open `/tmp/cv-test/*.pdf` and `DIGEST_DATA/reports/<today>.html` and show the user both. Tune `TITLE_OK`, `KEYWORDS` and
the queries until the digest shows the roles they want.

## 5. Install (ask the user first)

```sh
setup/install_launchd.sh .venv/bin/python        # daily digest at 08:00 (+ at login, hourly retry, once a day)
claude setup-token > "$(python3 jobkit.py path DIGEST_DATA)/.claude-token"   # only if unattended runs can't reach the CLI login
python3 setup/render_prompts.py                  # builder brief, Herdr reviewer templates, Claude Code cv-builder skill
```

`render_prompts.py` never overwrites existing files without `--force`. Afterwards, add the user's own rules (banned
claims, fixed wording) to the installed `~/.claude/skills/cv-builder/SKILL.md`.

## 6. Daily use (what to tell the user)

- **Every morning:** the digest opens in the browser. Core = remote or home region; relocation = elsewhere. A/B/C grades
  come with a reason; "(unverified)" means the posting text couldn't be read.
- **"Make a CV for <link>":** the cv-builder skill saves the posting, writes the role analysis, generates, asks about
  unconfirmed skills, runs the reviewer and builds the letter.
- **"Update my tracker":** `tracker/update.sh` (or tell the agent to follow `tracker/UPDATE-PROMPT.md`).
- New facts go into `master-profile.yaml` (and `RULES-SHORT.md`), never straight into a generated CV.

## Layout reference

See `README.md` for what each tool does and the architecture. Code reads settings only through `jobkit.py`
(`from jobkit import S, path`); shell scripts use `python3 jobkit.py path NAME`. Keep new personal values in
`jobkit_settings.py` and add a sample value for them in `personal.example/jobkit_settings.py`.
