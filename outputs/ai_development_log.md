# AI development log

This log records AI-assisted work performed on 12 December 2026. It does not claim that earlier work did not use AI; earlier use is not independently documented in this repository and should be reconciled against the user's original records before submission.

| Date (UTC) | Work assisted | Human verification / limits |
|---|---|---|
| 2026-12-12 | Reviewed project status, Git state, scheduler/collector and available evidence. | Status counts were checked against the live Oracle project database. No historical checkpoint commits were reconstructed. |
| 2026-12-12 | Removed embedded credential literals from tracked code, excluded local `.env`, improved README and data documentation, corrected the poll API to use POST, and bound the demo server to localhost. | No credential values are reproduced in this log. The student should review all security-related changes and rotate any credentials that may have been exposed previously. |
| 2026-12-12 | Generated analysis figures and machine-readable Q1/Q2/Q3 and robustness outputs; corrected stale slot counts and test-period forecast cutoff logic. | Q2 alternative-model test comparison is unavailable because `saved_decisions` contains zero rows. Q3 is an ex-post scenario, not realized emissions reduction. |
| 2026-12-12 | Added API integration tests and an exporter for outcome, poll-metadata and fit-manifest CSV snapshots. | Test suite result after these changes: 21 passed, including a regression test for the Q3 savings sign. Exporter excludes raw quarantine bodies and credentials. |
| 2026-12-12 | Drafted `outputs/final_report_draft.md`, a formatted DOCX and PDF for review. | Draft contains explicit unknown cover fields and caveats. Student must verify approved title, ID, semester, approval artifact, exact commit, policy-required declaration and factual content. |

## Student responsibility

The student must read and understand the submitted code, methods, results and report; correct errors; add any missing accurate AI-use records; complete the university's prescribed declaration; and retain this record in the repository. No data, result, approval, stakeholder interview, checkpoint date or test-period decision was invented to fill a gap.
