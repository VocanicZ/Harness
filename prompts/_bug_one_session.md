ONE-SESSION BUG PATH (HARNESS_BUG_ONE_SESSION, opt-in): NO triage session ran for this bug. The text below calls it
"triaged" and its body "refined": that is not true here. Do the triage yourself first, in this session:
- Read the bug (step 1 below) and confirm it is a real, fixable defect: reproduce it, or find the root cause.
- If it is NOT (cannot reproduce, not a bug, a duplicate — link it — or won't fix): do not write code. Close the
  issue with a comment that explains the call, remove `{{LABEL_WORKING}}`, and stop.
- If it IS: write its reproduction and a short `## Acceptance` into the issue body
  (gh issue edit {{ISSUE}} -R {{SLUG}} --body-file <file>), then fix it exactly as the steps below say, regression
  test first. Do not flip any label: the fix's merged PR closes the issue as usual.

