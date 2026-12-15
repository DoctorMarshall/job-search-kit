---
name: cv-builder
description: Make a tailored CV and cover letter from a job posting, using the candidate's master profile and job-search-kit's generate_cv.py, then run the independent reviewer.
---
<!-- Claude Code skill template. Replace <KIT>, <CV_ROOT>, <CV_PROFILE_DIR>, add the candidate's own style rules,
     and save to ~/.claude/skills/cv-builder/SKILL.md (outside the repo). -->
# cv-builder

The CV text comes only from `<CV_PROFILE_DIR>/master-profile.yaml`, and only from facts with `status: confirmed`.
You select and order facts. You never write new claims. Nothing about the candidate leaves the machine.

## Workflow
1. Save the posting: create `<CV_ROOT>/<Company>/<Role>/job-posting.md` (posting text, URL, date saved, pay and process if given).
2. Write `<CV_ROOT>/<Company>/<Role>/role-analysis.yaml` (format: `<KIT>/cv/role-analysis.schema.yaml`), starting from the nearest
   archetype in `<CV_PROFILE_DIR>/archetypes/`. Only ids that exist in the master profile. A useful fact that is missing or not
   confirmed goes into `questions_for_candidate`.
3. Generate: `python3 <KIT>/cv/generate_cv.py "<folder>/role-analysis.yaml"`. Exit 0 = OK, 1 = does not fit 2 pages
   (change pins or max_bullets), 2 = lint error (banned phrase, em dash, never_claim_terms).
4. Show the candidate a short fit verdict (requirement by requirement) and ask, in one list, about every posting skill that is
   not confirmed. Record answers in the master profile, regenerate.
5. Independent review: `hc run --bg --name cv-review-<job> --cwd "<folder>" cv-reviewer "Application folder: <folder> ..."`
   (template: `<KIT>/cv/prompts/cv-reviewer.md`). Show the CV only after the review.
6. Apply fixes in the sources (role-analysis.yaml, master-profile.yaml), never in generated HTML. Regenerate.
7. Cover letter: copy `<KIT>/cv/build_letter.py` into the folder, fill it in, run it (1 page).

For 2+ postings use `<KIT>/cv/launch_batch.sh <batch> "<Company>/<Role>" ...` (one sonnet builder + one lite review).
