#!/bin/bash
# Incremental tracker update. Needs claude.ai Gmail + Wispr Flow connectors (they work in `claude -p` on this Mac; verified 2026-12-07).
# Usage: ./update.sh [--dry] [--model sonnet]   (default model haiku; sonnet if haiku fails to produce valid JSON)
set -u
CODE="$(cd "$(dirname "$0")" && pwd)"; MODEL=haiku; DRY=0
# data folder (applications.json, patches) comes from personal/jobkit_settings.py: TRACKER_DATA
T="$(python3 "$CODE/../jobkit.py" path TRACKER_DATA)" || exit 1
while [ $# -gt 0 ]; do case "$1" in --dry) DRY=1;; --model) shift; MODEL="$1";; esac; shift; done
fallback() { cat <<MSG
update.sh could not run the connector scan ($1).
Ask a Claude session with the Gmail + Wispr connectors to run it instead:
  "Read $CODE/UPDATE-PROMPT.md, scan Gmail+Wispr (read-only) since $SINCE, write the JSON to $T/patch.json,
   then run: python3 $CODE/merge_patch.py $T/patch.json"
MSG
exit 1; }
command -v claude >/dev/null || { SINCE="last_scan"; fallback "claude CLI not found"; }
SINCE=$(python3 -c "import json,datetime as d;s=json.load(open('$T/applications.json'))['last_scan'];print((d.date.fromisoformat(s)-d.timedelta(days=1)).isoformat())")
TODAY=$(date +%F)
IDX=$(python3 - <<PY
import json
d=json.load(open("$T/applications.json"))["applications"]
print("KNOWN_APPS (company|role|status):")
for a in d: print(f'{a["company"]}|{a["role"][:45]}|{a["status"]}')
print("KNOWN_REFS:", ",".join(e["ref"] for a in d for e in a["events"] if e["source"]=="gmail")[:6000])
PY
)
PROMPT="$(cat "$CODE/UPDATE-PROMPT.md")

SINCE=$SINCE  TODAY=$TODAY
$IDX"
[ $DRY = 1 ] && { echo "$PROMPT" | wc -c | xargs echo "prompt chars:"; exit 0; }
OUT="$T/patch-$TODAY.json"
RES=$(cd "$T" && claude -p --model "$MODEL" --tools "ToolSearch" --output-format json \
  --allowedTools "ToolSearch" "mcp__claude_ai_Gmail__search_threads" "mcp__claude_ai_Gmail__get_thread" "mcp__claude_ai_Gmail__get_message" "mcp__claude_ai_Gmail__list_labels" \
  "mcp__claude_ai_Wispr_Flow__search_meetings" "mcp__claude_ai_Wispr_Flow__search_calendar_events" "mcp__claude_ai_Wispr_Flow__get_meeting" "mcp__claude_ai_Wispr_Flow__get_meeting_by_calendar_id" \
  --disallowedTools "mcp__claude_ai_Gmail__send_message" "mcp__claude_ai_Gmail__create_draft" "mcp__claude_ai_Gmail__reply" "mcp__claude_ai_Gmail__forward" "mcp__claude_ai_Gmail__trash_message" "mcp__claude_ai_Gmail__trash_thread" "mcp__claude_ai_Gmail__label_thread" "mcp__claude_ai_Gmail__label_message" "mcp__claude_ai_Gmail__update_message_labels" "mcp__claude_ai_Wispr_Flow__add_to_meeting_notes" "mcp__claude_ai_Wispr_Flow__edit_meeting_notes" "mcp__claude_ai_Wispr_Flow__edit_memory" \
  -- "$PROMPT" 2>"$T/last-error.log") || fallback "claude -p failed, see $T/last-error.log"
echo "$RES" | python3 -c "
import sys,json;d=json.loads(sys.stdin.read());r=d.get('result','');open('$OUT','w').write(r)
u=d.get('usage',{});print('tokens in/out/cache:',u.get('input_tokens'),u.get('output_tokens'),u.get('cache_creation_input_tokens',0)+u.get('cache_read_input_tokens',0),'cost',d.get('total_cost_usd'))" || fallback "bad claude output"
python3 -c "import json;r=open('$OUT').read();json.loads(r[r.find('{'):r.rfind('}')+1])" 2>/dev/null || { echo "Model returned no valid JSON ($OUT). Retry: ./update.sh --model sonnet"; exit 1; }
python3 "$CODE/merge_patch.py" "$OUT"
