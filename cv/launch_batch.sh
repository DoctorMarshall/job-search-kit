#!/bin/zsh
# usage: launch_batch.sh <batchname> "<folder1>" "<folder2>" ...   (folders relative to CV_ROOT)
# Regenerates DIGEST.md, then starts ONE sonnet builder agent in a Herdr terminal (hc) that follows
# BUILDER_BRIEF (personal/jobkit_settings.py) for every folder and reports back to this terminal.
KIT="$(cd "$(dirname "$0")/.." && pwd)"
CV_ROOT="$(python3 "$KIT/jobkit.py" path CV_ROOT)" || exit 1
BRIEF="$(python3 "$KIT/jobkit.py" path BUILDER_BRIEF)" || exit 1
name=$1; shift
python3 "$KIT/cv/make_digest.py" >/dev/null
list=""; for f in "$@"; do list="$list $CV_ROOT/$f ;"; done
hc run --bg --name "build-$name" --cwd "$CV_ROOT" claude --model sonnet --permission-mode auto \
  "Read $BRIEF and follow it for these application folders, in order:$list Batch name: $name. Lead terminal (report to it): ${HC_TERMINAL_ID}." | tail -1
