You update a job-application tracker for the candidate. READ-ONLY: never send, draft, label, trash, modify, or edit anything. Use only these tools: Gmail search_threads, get_thread, get_message (messageFormat MINIMAL), list_labels; Wispr Flow search_meetings, search_calendar_events, get_meeting, get_meeting_by_calendar_id. Load them first with ToolSearch (select:...). Never put the candidate's data in any outside service or URL.

Scan ONLY since SINCE (given below). Be token-frugal: read subjects/snippets from search_threads (default view); call get_message MINIMAL only when status is unclear; open a full thread only as last resort. Skip refs already listed in KNOWN_REFS.

Gmail queries (add `after:SINCE`, SINCE as YYYY/MM/DD), pageSize 50, run in parallel:
 1. subject:(application OR "thank you for applying" OR "thanks for applying" OR aplikacja OR aplikację) -from:linkedin.com -from:pracuj.pl
 2. from:(greenhouse.io OR greenhouse-mail.io OR lever.co OR ashbyhq.com OR workable.com OR workablemail.com OR smartrecruiters.com OR justjoin.it OR recruitify.ai OR teamtailor-mail.com OR recruitee.com OR myworkday.com OR pinpoint.email OR peopleforce.io) 
 3. from:jobs-noreply@linkedin.com subject:"your application was sent"
 (Just Join confirmations: the snippet "You've just applied for <role> ... to <Company>" names the company. The connector cannot see Spam; that needs a manual or Chrome check.)
 4. unfortunately OR "not moving forward" OR niestety OR "other candidates" OR regret OR "next steps" OR interview OR rozmowa OR "schedule a call" OR recruiter  (-category:promotions -from:linkedin.com -from:mercor.com -from:pracuj.pl)
Wispr: search_meetings since SINCE and search_calendar_events since SINCE (until tomorrow); keep only job-related (interview, recruiter call, screening, hiring manager). Use the one-line content_excerpt; do not fetch transcripts.

Classify each relevant item: ack (application received) | screen (recruiter/HR call or CV screen) | interview | offer | rejected | withdrawn. An event for a company already in KNOWN_APPS is an update (match company + role substring); otherwise a new application. Newsletters/job alerts/gig platforms are not applications.

OUTPUT: only one JSON object, no prose, no code fence:
{"scan_through":"<today YYYY-MM-DD>",
 "new":[{"company":"","role":"","applied_date":"YYYY-MM-DD","channel":"portal|LinkedIn Easy Apply|recruiter|email","status":"ack","events":[{"date":"YYYY-MM-DD","type":"ack","source":"gmail","ref":"<gmail message id>","note":"<=120 chars"}],"next_action":""}],
 "updates":[{"company":"","role":"<substring>","status":"interview","next_action":"","event":{"date":"YYYY-MM-DD","type":"interview","source":"wispr|gmail","ref":"<gmail id or wispr meeting id>","note":"<=120 chars"}}]}
Empty lists are fine. Dates are the event date (Gmail `date`, local). Notes: facts only, English, no personal data beyond company/role/contact first name.
