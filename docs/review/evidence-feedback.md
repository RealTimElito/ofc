# Evidence review feedback

Follow-up to the frozen-evidence reviewer UI in PR #3.

A pending keyword request cleared the results area while its loading message appeared above the frozen report. Put “Searching…” in the results area, and show the no-match outcome only after an empty response. Direct citation requests instead say “Opening cited evidence…”. Existing cancellation, identity verification and stale-response protection remain in effect.

Focus and scroll the evidence heading after the returned content renders. This removes reliance on focusing the old heading before React commits the response. The reported off-screen evidence outcome was not reproduced in Chromium at desktop and compact viewports; explicit positioning is a robustness improvement. Unit tests check pending versus empty outcomes and post-render positioning; browser assertions check heading and passage visibility.

A separate restricted-pilot issue: a POST model health probe can be denied by an ingress method policy. The report editor currently describes any probe error as an unreachable model endpoint. A policy denial does not demonstrate a model outage, and it does not affect frozen evidence search. Track an accurate unavailable/blocked health-check state separately; do not broaden ingress permissions merely to silence the warning.

Recommendation: direct citation navigation and keyword search are ready for human acceptance testing after this follow-up passes validation. Keep hybrid retrieval disabled pending its separate qualification. Practice-review results do not establish comparative search effectiveness or replace human UAT. Reviewer submissions, account records and answer keys are private and are not included here.
