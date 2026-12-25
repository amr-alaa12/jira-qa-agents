# Member 2 — pipeline and sandbox

This Python worker fits into the team's backend. Its scope is page 2 of `unfinished-requirements.pdf`. The shared Python modules and regression tests were adapted from [the repository linked by the technical document](https://github.com/amr-alaa12/jira-qa-agents/tree/1d5a111d4e1814e065ad436d40082a2defc4ad7f). Use the project root as the working directory.

## Run the checks

PowerShell with Python 3.12 or later

```powershell
# Skip environment creation if .venv already exists
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

The default tests use mongomock and simulated model and Docker responses. A live MongoDB test run drops and recreates the dedicated jira_qa_agents_test database per test. Point it at a test server. For the live sandbox check, start Docker in Linux container mode and build the image first.

```powershell
$env:TEST_MONGODB_URI = "mongodb://127.0.0.1:27017"
docker build -t grad-member2:local sandbox
$env:RUN_DOCKER_TESTS = "1"
.\.venv\Scripts\python.exe -m pytest -q
```

## Workflow and handoff

The proposal's independent generators and bounded healing loop follow technical document section 4.1.4, algorithms 1–3. See also NFR05, NFR07 and appendices D.3 and D.5. The worker uses MongoDB and local artifact files.

| Requirement | Implementation and integration contract |
| --- | --- |
| FR11 | Each generation call receives a new brief containing only the same model's prior output on that track. Reviewer messages are model-specific. Shared feedback is cleaned of fenced blocks, inline code, copied lines and quoted source fragments. Keep generator sessions separate. |
| FR12 | Read `StoryRun.candidates` for every valid output including losers. Identify a candidate by story key, run ID, track, version and model. Versions start at 1 for each track in a run. Models A and B compete in the same version. |
| FR17 | `SandboxRunner` starts a fresh non-root container per attempt. Inputs are Python source files named `solution.py` and `test_solution.py`. Tests use pytest and can use Playwright. The runner has a 120-second default deadline, no host mounts, no external network, a read-only root and bounded memory, CPU and processes. No local execution fallback. |
| FR18 | Each attempt has a numbered MongoDB result and a log under `storage/sandbox`. The log retains up to 2,000 lines and 262,144 characters. The selected pair must complete all configured runs. |
| FR21 | A classification is provisional for missing confidence, confidence below 0.5 or explicitly insufficient evidence. |
| FR24 | Retry infrastructure failures unchanged. Triage retries replace only affected slots. A shared run-level retry limit survives healing and rejection. Exhaustion escalates without spending a heal. |
| FR26 | Low scores, triaged defects and rejections use one heal budget. Pass the calculated limit as `max_heals` to `Designer.run`. |
| FR31 | Member 1 calls `run, tracks = designer.reject(run_id, expert, ["tests"], "Cover an empty cart.")` or uses `"code"`. The worker claims a pending review, preserves the original story and configuration, regenerates the named track, rescores and executes again. The API schedules designer.execute(run, tracks) when tracks remain. |
| FR37 | Read `StoryRunRepository(db).get(run_id).events` in list order. Each decision has a UTC timestamp, stage, detail and applicable track, model, version or execution number. |

## Connect the worker

Set `MONGODB_URI` and `MONGODB_DB` in the worker environment. The following example expects an imported story and the team's generator, review and triage adapters implementing the protocols in `backend/designer.py`.

```python
from backend.db import get_database, init_db
from backend.designer import Designer
from backend.sandbox import SandboxRunner

def verify(story_key, site_id, limit, test_generator, code_generator, reviewer, triage):
    db = get_database()
    init_db(db)
    designer = Designer(db, test_generator=test_generator, code_generator=code_generator,
                        reviewer=reviewer, triage=triage, sandbox=SandboxRunner(timeout=120))
    return designer.run(story_key, site_id=site_id, max_heals=limit)
```

Keep Docker access on a dedicated worker. The sandbox input limit is 1 MiB after encoding. Candidate history is embedded in the MongoDB run document, so keep the total below MongoDB's 16 MiB document limit. Review endpoints, Jira integration, screens, configuration administration and model training are outside this assignment.