# Jira QA Agents

[![CI Status](https://github.com/amr-alaa12/jira-qa-agents/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/amr-alaa12/jira-qa-agents/actions/workflows/ci.yml)
[![Python 3.10 | 3.11 | 3.12](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue.svg)](https://www.python.org/)

**Jira UI Automation System Using Self-Healing**  
*Graduation Project 2026/2027 — Faculty of Computer Science, Misr International University (MIU)*  
**Supervision:** Dr. Nada Shorim, Eng. Asmaa Maher
**Team Members:** Amr Alaa (Lead), Zayd Ali, Ahmed Hesham, Omar Rashwan, Moataz

---

## Project Overview

The system takes a Jira user story with acceptance criteria and generates the code for it, together with the **unit tests** (pytest) that check it. Two independent tracks write the tests and the code, so a mistake in one is caught by the other. Every failure is classified before anything is repaired, only the failed track is generated again, and a human expert approves the result.

## How It Works

1. **Input:** the user signs in with Jira and the stories are synced with their acceptance criteria.
2. **Generation:** the Designer sends one brief to the tests track and one to the code track. Models A and B each write a candidate for both tracks. Neither track sees the other's output.
3. **Review:** a different model scores the candidates. The best tests (T\*) and the best code (C\*) are kept, and each must reach the score threshold.
4. **Execution:** the tests run against the code in a sandbox, several times, to reveal flaky tests.
5. **Triage:** each failure is a test case issue, a code bug, flaky, or an environment error.
6. **Heal or escalate:** the failed track is generated again with its feedback, which uses one heal. Environment errors are only re-run. When no heals are left, the story goes to a human.
7. **Evidence report:** a human expert reviews the tests, code, scores and runs, and approves the story.

## Project Structure

| Folder | Contents |
| :--- | :--- |
| `backend/` | The API, the database code and the Designer (see below) |
| `frontend/` | The React app (Vite, Tailwind CSS). It reaches Jira, the database and Model B only through the backend |
| `ai_models/` | Model B: its prompts and its server ([how to run it](ai_models/README.md)) |
| `datasets/` | `scenarios/`: the 18 test scenarios used to check the pipeline |
| `tests/` | Tests of the backend and the Designer |
| `prototype/` | The first prototype: requirement classifier, test case generator, dataset and command-line Jira connector |

Main files in `backend/`:

| File | Purpose |
| :--- | :--- |
| `schemas.py` | The data formats shared by all parts |
| `designer.py` | Takes one story through the whole pipeline |
| `heal_control.py` | Recommends the heal limit and decides heal or escalate |
| `pipeline.py` | Connects the real generators, Reviewer, Sandbox and Triage to the Designer |
| `approval.py` | What a human expert decides: approve or take over |
| `jira_comments.py` | Reports the outcome of a run in Jira |
| `artifacts.py`, `evidence_report.py` | Save the tests, code, logs and reports in MongoDB and under `storage/artifacts/` |
| `story_runs.py` | Saves the status and heals of each run |
| `jira_connector.py` | Reads stories from the signed-in user's Jira |
| `model_gateway.py`, `model_b_generator.py` | Call the models; write code and tests with Model B |
| `main.py`, `api/`, `auth.py` | FastAPI application, endpoints and Jira sign-in |
| `db.py`, `models.py`, `repositories.py` | MongoDB access |

The generators, Reviewer, Sandbox and Triage are passed to the Designer as parameters. Model B's generator is real; the others are fakes in the tests until they are added in `pipeline.py`. Until then runs cannot start (the app says which part is missing), and Model B's files are shown as drafts that have not been run or reviewed.

## Human Approval

An administrator (`ADMIN_EMAIL`) chooses the human experts under **Settings**. The **Runs** section of a story shows its history and evidence. An expert can approve a run, reject it with feedback, or take over an escalated one. Details: [design](docs/design/human-approval-and-traceability.md).

To report outcomes in Jira, add the `write:jira-work` permission in the Atlassian developer console, set `JIRA_COMMENTS=true` and sign in again. The links open only where the front end can be reached, so set `FRONTEND_URL` to its public address.

```
browser -> frontend (React) -> backend (FastAPI) -> MongoDB
                                        |-> Jira
                                        |-> Model B server (GPU)
```

## Getting Started

```bash
pip install -r requirements.txt
cp .env.example .env               # then fill in the values
uvicorn backend.main:app --reload  # needs a running MongoDB

# in a second terminal (needs Node.js 22.12 or newer)
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 (not 127.0.0.1: the front end and the backend share the sign-in cookie, so both must use the same host name). To write drafts, also start the [Model B server](ai_models/README.md).

### On Vercel

`vercel.json` deploys the backend and the React app on one address, so they share the sign-in cookie. The app's own files go to the browser and every other path goes to the backend, so new API paths need no change here.

To put a new feature on the site:

1. **API:** add a file in `backend/api/` and include its router in `backend/main.py`.
2. **Screen:** add the call to `frontend/src/api.js` and the component in `frontend/src/`.
3. **Pipeline part** (Reviewer, Sandbox, Triage): return it from `get_parts` in `backend/pipeline.py`. **Settings > Connections** then shows it as connected, and runs can start when none is missing.
4. **Python package:** add it to `pyproject.toml` (Vercel) and `requirements.txt` (tests).
5. **Secret:** add it in Vercel under **Settings > Environment Variables** and redeploy.

Each push to `main` updates the site. Each push to another branch gets a preview address, which shows the screens but has no database or sign-in. `tests/test_vercel.py` fails if a file that the backend needs would be left out.

**Model B:** start it on [Colab](ai_models/README.md), then an administrator pastes its address and key under **Settings > Connections**. No redeploy is needed. `FRONTEND_URL` is not needed there; if it is set, it must be the site's own address.

Run the tests (no MongoDB or API keys needed):

```bash
pytest
```

GitHub Actions runs the same tests on every push.

## Technology Stack

- **Backend:** Python, FastAPI, Pydantic
- **Front end:** React, Vite, Tailwind CSS
- **Database:** MongoDB
- **Requirements source:** Jira REST API
- **Generated tests:** pytest unit tests
- **Architecture:** multi-agent system with large language models

## Research and Evaluation

- Completeness of the generated tests and their traceability to the acceptance criteria.
- Share of stories verified, with and without healing.
- Accuracy of the failure classification.
- Success rate of heals, and the number of heals needed.
- Comparison between single-model and multi-model generation.
- Limitations, reliability and reproducibility of the generated outputs.

## Literature Review

The research draws on existing work in:

- User story quality assessment and requirements engineering.
- Functional and non-functional requirements classification.
- LLM-based test case and test script generation.
- Multi-agent LLM orchestration for software engineering.
- Self-healing tests and automated program repair.

Relevant papers, implementation notes, and experimental findings will be documented throughout the project.

