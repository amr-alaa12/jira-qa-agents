# Human approval, escalation and traceability

Covers FR05, FR30, FR32, FR33, FR35, FR36 and FR38. Owner: Zayd Ali.

## Goal

A human expert can judge every finished run, and anyone who can see the story in Jira can find out what happened to it and open the evidence.

**Not included:** Models A, C and D, the Sandbox, changing the story's status in Jira, and new sign-in methods.

## Decisions

| Question | Chosen | Alternative and why not |
| :--- | :--- | :--- |
| What happens after a rejection? | Heal the chosen tracks and run again; each track uses one heal. With too few heals left, the run escalates. | Only record it: someone would have to start again by hand. |
| Where are artifacts kept? | MongoDB, as well as on disk. | Disk only: Vercel does not keep files, so links would break. |
| How does a run execute? | In the background of the backend; the state is saved after every step. | Inside the request: it can take longer than one request may last. A job queue: another service to operate. |

## Prerequisites

- Every run needs a Reviewer, a Sandbox and a Triage. They are teammates' parts and do not exist yet, so real runs cannot start until they are connected in one new file, `backend/pipeline.py`. Tests use fakes.
- Writing to Jira needs the `write:jira-work` permission in our settings **and** in the Atlassian developer console. Everyone must sign in again afterwards. Asking for a permission that the console does not have breaks sign-in, so comments are off until `JIRA_COMMENTS=true` is set.
- A link in Jira opens for other people only when the front end is deployed. With `FRONTEND_URL=http://localhost:8501` it opens only on a computer that runs the app.

## Data

`StoryRun` gains:

- `site_id`, `interface_skeleton`, `started_by`
- `attempts`: for each round, the tracks generated, scores, sandbox runs, triage results and feedback
- `decisions`: approve, reject or take over, with the expert's id and name, the time, and for a rejection its tracks and feedback
- `artifact_ids`: the files of this run
- `jira_comment`: not posted, posted or failed, with the reason

`StoryStatus` gains `taken_over`. Feedback, sandbox runs and artifacts also gain `site_id`, so two Jira sites with the same story key never mix. The unique index on sandbox runs becomes (site, story, run number). Runs saved without a site are not shown by the API.

## API

| Endpoint | Who | Result |
| :--- | :--- | :--- |
| `POST /stories/{key}/runs` | anyone who can see the story | 202 and the run |
| `GET /stories/{key}/runs` | same | runs, newest first |
| `GET /runs/{id}` | same | one run with its attempts |
| `GET /runs/{id}/artifacts` and `/{artifact_id}` | same | the files of the run |
| `POST /runs/{id}/approve` | human expert, admin | `passed` |
| `POST /runs/{id}/reject` | human expert, admin | heals or escalates |
| `POST /runs/{id}/take-over` | human expert, admin | `taken_over` |
| `POST /runs/{id}/jira-comment` | anyone who can see the story | posts a comment that failed or is missing |

A story or run that the user cannot see is always 404.

## Rules

**Starting a run (FR05).** Checked in this order: no acceptance criteria is 409 with the reason; a missing part is 503 and names it; a run already in progress or awaiting approval for the story is 409.

**Approve (FR30, FR32).** Only from `awaiting_approval`. The status is `passed`, shown as "Verified" with the expert's name and the time.

**Reject (FR30).** Only from `awaiting_approval`. Needs feedback that is not blank and at least one track. The feedback is cleaned like all other feedback, so one track never sees the other's work. If a needed part is missing, nothing changes and the answer is 503.

**Take over (FR33).** Only from `escalated`. It is a final state: the expert finishes the work by hand.

**Two experts at once.** The status changes in one database step, so the first decision wins and the second gets 409.

**Interrupted runs.** A run in progress that has not been saved for 60 minutes is escalated with the reason "the server stopped".

**Jira comment (FR35).** Posted when a run becomes `passed` or `escalated`. It holds the result, the heals used, the final scores, the escalation reason if any, and a link to the run in the app. It never holds code. It is posted as the approving expert, or as the person who started the run when it escalates, so it appears under that person's name. A failure never changes the result of the run; it is saved and can be retried.

**Artifacts (FR35).** The content is stored in MongoDB. Text above 5 MB is cut, with a note at the end. If the disk is read-only, only the MongoDB copy is kept.

**Settings (FR38).** The size steps, the heals for larger stories and the priority caps move from constants into `Config`, with the current values as defaults. Steps must rise and every heal count must be at least 1. Settings left out of `PUT /config` keep their saved value. Only admins can change them.

## Screens (Streamlit)

- **Runs** section on a story: start a run, the history, and the details of the selected run (status, attempts, evidence, files).
- **Review** section in those details: Approve and Reject, or Take over. Shown only to experts and admins.
- **Settings** page: admins only.
- The sections of a story are buttons instead of tabs, so a link can open **Runs** directly.
- A link from Jira opens the run directly, also when the reader has to sign in first.

## Tests

Every rule above gets a test, including access from another Jira site, the wrong role, two decisions at once, a failed Jira comment and an interrupted run. The 18 scenarios must give the same results as before. The screens are checked in a browser with fake parts and a fake Jira; no real Jira comment is posted during testing.

## Shared files

This changes `schemas.py`, `designer.py` and `heal_control.py`, which are Amr's. Amr must agree before this is merged into `main`.
