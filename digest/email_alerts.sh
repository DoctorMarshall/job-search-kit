#!/bin/bash
# Daily: extract job offers from Pracuj.pl + LinkedIn job-alert emails, plus a list of new LinkedIn messages (read-only Gmail via claude -p).
# Writes cache/email-alerts-YYYY-MM-DD.json, which jobs.py reads as source "email". Added 9 Dec 2026.
# Usage: ./email_alerts.sh [SINCE_YYYY/MM/DD]
set -u
CODE="$(cd "$(dirname "$0")" && pwd)"; TODAY=$(date +%F)
# data folder (cache/) comes from personal/jobkit_settings.py: DIGEST_DATA
D="$(python3 "$CODE/../jobkit.py" path DIGEST_DATA)" || exit 1
SINCE="${1:-$(date -v-2d +%Y/%m/%d)}"
OUT="$D/cache/email-alerts-$TODAY.json"
read -r -d '' PROMPT <<P
You extract job offers from job-alert emails. Use ONLY the Gmail tools (read-only). Never modify anything.
1. search_threads query: (from:jobalert@wysylka.pracuj.pl OR from:jobalerts-noreply@linkedin.com OR from:jobs-noreply@linkedin.com) after:$SINCE  (pageSize 50, all pages).
2. get_thread each result. From each email list every job offer: title, company, city/location, salary text if shown, and the job URL with the tracking query string REMOVED (pracuj: keep https://www.pracuj.pl/praca/...,oferta,ID ; LinkedIn: https://www.linkedin.com/jobs/view/ID/). Skip "recommended/may have missed" blocks? No: include them, mark section "rec".
3. Also search_threads: (from:messages-noreply@linkedin.com OR from:inmail-hit-reply@linkedin.com OR from:hit-reply@linkedin.com) after:$SINCE and list sender display name + subject for each (LinkedIn messages; their text is not in the email).
Output ONLY one JSON object, no prose:
{"jobs":[{"src":"pracuj|linkedin","title":"","company":"","where":"","salary":"","url":"","section":"top|rec","email_date":"YYYY-MM-DD"}],"li_messages":[{"from":"","subject":"","date":"YYYY-MM-DD"}]}
Dedupe jobs by url.
P
RES=$(cd "$D" && claude -p --model haiku --tools "ToolSearch" --output-format json \
  --allowedTools "ToolSearch" "mcp__claude_ai_Gmail__search_threads" "mcp__claude_ai_Gmail__get_thread" "mcp__claude_ai_Gmail__get_message" \
  --disallowedTools "mcp__claude_ai_Gmail__send_message" "mcp__claude_ai_Gmail__create_draft" "mcp__claude_ai_Gmail__reply" "mcp__claude_ai_Gmail__forward" "mcp__claude_ai_Gmail__trash_message" "mcp__claude_ai_Gmail__trash_thread" "mcp__claude_ai_Gmail__label_thread" "mcp__claude_ai_Gmail__label_message" "mcp__claude_ai_Gmail__update_message_labels" "mcp__claude_ai_Gmail__unlabel_thread" "mcp__claude_ai_Gmail__unlabel_message" \
  -- "$PROMPT" 2>"$D/cache/email-alerts-error.log") || { echo "email_alerts: claude -p failed"; exit 1; }
echo "$RES" | python3 -c "
import sys,json;d=json.loads(sys.stdin.read());r=d.get('result','')
j=json.loads(r[r.find('{'):r.rfind('}')+1]); json.dump(j,open('$OUT','w'),ensure_ascii=False,indent=1)
print('email_alerts:',len(j.get('jobs',[])),'jobs,',len(j.get('li_messages',[])),'LinkedIn messages; cost',d.get('total_cost_usd'))" || { echo "email_alerts: no valid JSON"; exit 1; }
