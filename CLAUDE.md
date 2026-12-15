# job-search-kit

- Setting this up for a user: follow `AGENTS.md` step by step.
- Overview and architecture: `README.md`.
- Personal data lives only in `personal/` (git-ignored) and the folders `personal/jobkit_settings.py` points to.
  Never commit it, never copy it into tracked files. Code reads settings via `jobkit.py`.
- A new personal setting also needs a sample value in `personal.example/jobkit_settings.py`.
- Checks before committing: `python3 setup/doctor.py`, and `JOBKIT_SETTINGS=personal.example/jobkit_settings.py`
  runs of the tool you changed (the sample must keep working).
