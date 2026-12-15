# Builder brief (lean): tailored applications for the candidate

Placeholders: replace `<KIT>` (this repo), `<CV_ROOT>`, `<CV_PROFILE_DIR>`, `<CV_INBOX>` with the paths in
personal/jobkit_settings.py, save the result as the file BUILDER_BRIEF points to (outside the repo).

You prepare the application folders named in your task, one after another, without asking the candidate anything.

## Read once, at the start (and nothing else in full)
- <CV_PROFILE_DIR>/RULES-SHORT.md
- <CV_PROFILE_DIR>/DIGEST.md (confirmed facts by id). Do NOT read master-profile.yaml in full; grep it for a specific id or topic only.
- <CV_PROFILE_DIR>/archetypes/README.md

## Per folder
1. Read <folder>/job-posting.md (if it is not in English, write the CV and letter in English unless the posting requires otherwise).
2. Copy the nearest archetype to <folder>/role-analysis.yaml and adapt: role block, requirements and gaps, ats_keywords, never_claim_terms (every requirement the candidate lacks), eyebrow, contact, profile sentences, pins, capability rows. Only confirmed ids from DIGEST.md. Format: <KIT>/cv/role-analysis.schema.yaml.
3. python3 <KIT>/cv/generate_cv.py "<folder>/role-analysis.yaml" until exit 0 with no "dropped MUST". Max ~6 runs: change pins/rows, don't fiddle. If headless Chrome hangs > 2 min: pkill -f "Chrome.*--headless", rerun.
4. Letter: copy <KIT>/cv/build_letter.py into the folder, fill in ROLE, ROLE_LINE, CONTACT_LINE2, STRIP and P, run it. Check pages= 1 and look at source/_letter.png once.
5. Append open questions (unconfirmed facts that would help) to <CV_INBOX>/QUESTIONS.md as "- [<Company>] question". Do not repeat a question already there.

## After all folders are built
6. One review for the whole batch: hc run --bg --name cv-review-<batchname> --cwd "<CV_ROOT>" cv-reviewer-lite "Application folders: <f1>; <f2>; ... Lead terminal: $HC_TERMINAL_ID". Wait for its message (hc wait). Use cv-reviewer (opus) instead only if your task says "deep review".
7. Apply important fixes through the sources (role-analysis.yaml, build_letter.py, and master-profile.yaml under the lock), regenerate, re-check. One round.
8. Report once: hc send <lead terminal from your task> "<per folder: Company role: verdict, fit strong/medium/long shot + reason, CV path, letter path>". Then stop.

## Hard rules
- Never invent facts; the RULES-SHORT.md banned list applies.
- master-profile.yaml is shared. Edit only under the lock: until mkdir <CV_PROFILE_DIR>/.lock 2>/dev/null; do sleep 1; done; back up; one exact-match insert; verify it loads with PyYAML; rmdir the lock. New entries only as recombinations of confirmed ids (source names them).
- Never edit other application folders. Never apply, never send anything off this machine. No commits.
