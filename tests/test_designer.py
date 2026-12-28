"""Task 2 tests: the Designer, on the scenarios dataset and on edge cases.

The AI parts and the Sandbox are fakes. The database code is the real one from
Task 1 (on the in-memory database of ``conftest.py``).
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from backend import artifacts
from backend.api.stories import get_story_fetcher
from backend.artifacts import list_artifacts
from backend.designer import (
    AgentError,
    Designer,
    MissingCriteriaError,
    build_brief,
    clean_feedback,
    complexity,
    select_best,
)
from backend.domain import Feedback
from backend.main import app
from backend.repositories import (
    ConfigRepository,
    FeedbackRepository,
    NotFoundError,
    RunRepository,
    StoryRepository,
)
from backend.schemas import (
    Config,
    Failure,
    GeneratedOutput,
    RunResult,
    Score,
    Story,
    TriageResult,
)
from backend.story_runs import StoryRunRepository
from tests.conftest import auth_header
from tests.scenarios import load_scenarios
from tests.test_stories_api import fake_fetch_stories

KEY = "KAN-1"


@pytest.fixture(autouse=True)
def artifacts_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(artifacts, "ARTIFACTS_DIR", tmp_path)
    return tmp_path


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #
class FakeGenerator:
    """Version 1 on the first brief, version 2 after one heal, and so on."""

    def __init__(self, track, failing_models=()):
        self.track = track
        self.failing_models = failing_models
        self.briefs = []

    @property
    def version(self) -> int:
        return len(self.briefs)

    def generate(self, brief, model):
        if model == "A":
            self.briefs.append(brief)
        if model in self.failing_models:
            raise AgentError("no answer")
        return GeneratedOutput(
            story_key=brief.story_key,
            track=self.track,
            model=model,
            content=f"{self.track} v{self.version} written by {model}",
        )


class FakeReviewer:
    """Scores 0.9, except for the versions listed in ``low``."""

    def __init__(self, low=()):
        self.low = low  # for example ["tests v1"]

    def score(self, story, candidate, *, interface_skeleton=""):
        low = any(candidate.content.startswith(version) for version in self.low)
        return Score(
            story_key=story.key,
            track=candidate.track,
            model=candidate.model,
            score=0.65 if low else 0.9,
            feedback="AC3 is not covered." if low else "",
        )


class FakeSandbox:
    """``behaviour(tests, code, run)`` returns None (pass), a message (fail)
    or "ENV" (environment error). Environment errors are re-run, as in Task 5.
    """

    def __init__(self, behaviour=lambda tests, code, run: None):
        self.behaviour = behaviour
        self.calls = []

    def run(self, story_key, code, tests, pass_runs, max_reruns):
        self.calls.append((code, tests))
        results, finished, reruns = [], 0, 0
        while finished < pass_runs:
            number = len(results) + 1
            message = self.behaviour(tests, code, number)
            broken = message == "ENV"
            results.append(
                RunResult(
                    story_key=story_key,
                    run_number=number,
                    passed=message is None,
                    environment_error=broken,
                    failures=[]
                    if broken or message is None
                    else [Failure(test_name="test_story", message=message)],
                )
            )
            if not broken:
                finished += 1
            elif reruns == max_reruns:
                break
            else:
                reruns += 1
        return results


class FakeTriage:
    """Reads the cause from the message; "flaky" from the runs themselves."""

    def classify(self, story, failure, tests, code, run_results):
        failed = sum(1 for result in run_results if not result.passed)
        culprit = "tests" if "tests" in failure.message else "code"
        if failed < len(run_results):
            return TriageResult(
                failure=failure, category="flaky", culprit_track=culprit, reason="Unstable."
            )
        category = "test_case_issue" if culprit == "tests" else "code_bug"
        return TriageResult(failure=failure, category=category, reason=f"{failure.message}.")


class World:
    """A Designer with its fakes and the real repositories."""

    def __init__(self, db, *, story=None, config=None, **parts):
        self.story = story or Story(
            key=KEY, title="Cart total", acceptance_criteria=["AC1: adds prices"], story_points=3
        )
        StoryRepository(db).add(self.story)
        ConfigRepository(db).update(
            config or Config(threshold=0.8, pass_runs=3, max_reruns=3, max_heals_default=3)
        )
        self.tests = parts.get("tests") or FakeGenerator("tests")
        self.code = parts.get("code") or FakeGenerator("code")
        self.sandbox = parts.get("sandbox") or FakeSandbox()
        self.designer = Designer(
            db,
            test_generator=self.tests,
            code_generator=self.code,
            reviewer=parts.get("reviewer") or FakeReviewer(),
            sandbox=self.sandbox,
            triage=parts.get("triage") or FakeTriage(),
        )

    def run(self, **kwargs):
        return self.designer.run(self.story.key, **kwargs)


def broken_until(track, version):
    """Every run fails until the track reaches ``version``."""

    def behaviour(tests, code, run):
        content = tests if track == "tests" else code
        return None if int(content.split()[1][1:]) >= version else f"wrong {track}"

    return behaviour


# --------------------------------------------------------------------------- #
# The scenarios dataset
# --------------------------------------------------------------------------- #
def scenario_parts(scenario) -> dict:
    """Fakes that produce the scenario's injected behaviour."""
    track = scenario.expected_healed_track

    def flaky(tests, code, run):
        return broken_until(track, 2)(tests, code, run) if run == 2 else None

    behaviours = {
        "clean_pass": lambda tests, code, run: None,
        "low_review_score": lambda tests, code, run: None,
        "code_bug": broken_until("code", 2),
        "test_case_issue": broken_until("tests", 2),
        "flaky_behavior": flaky,
        "environment_transient": lambda tests, code, run: "ENV" if run == 1 else None,
        "environment_persistent": lambda tests, code, run: "ENV",
        "budget_exhausted": broken_until("code", 99),
    }
    low = ["tests v1"] if scenario.injected_scenario == "low_review_score" else []
    return {
        "sandbox": FakeSandbox(behaviours[scenario.injected_scenario]),
        "reviewer": FakeReviewer(low=low),
    }


IN_SCOPE = [s for s in load_scenarios() if s.injected_scenario != "human_rejection_then_pass"]


def test_all_17_scenarios_are_covered():
    assert len(IN_SCOPE) == 17


@pytest.mark.parametrize("scenario", IN_SCOPE, ids=lambda s: f"{s.case_id}-{s.injected_scenario}")
def test_scenario(db, scenario):
    world = World(
        db,
        story=scenario.story,
        config=Config(
            threshold=scenario.threshold,
            pass_runs=scenario.pass_runs,
            max_reruns=3,
            max_heals_default=3,
        ),
        **scenario_parts(scenario),
    )
    run = world.run(max_heals=scenario.max_heals)

    if scenario.expected_final_status == "passed":
        assert run.status == "awaiting_approval"
        run = world.designer.approve(run.run_id)
    assert run.status == scenario.expected_final_status

    expected = scenario.expected_triage_category
    assert {t.category for t in run.triage_results} == ({expected} if expected else set())

    healed = scenario.expected_healed_track
    assert run.healed_tracks == ([healed] if healed else [])
    assert run.heals_used == len(run.healed_tracks) <= scenario.max_heals
    # Only the failed track was briefed again.
    assert world.tests.version == (2 if healed == "tests" else 1)
    assert world.code.version == (2 if healed == "code" else 1)


# --------------------------------------------------------------------------- #
# The flow
# --------------------------------------------------------------------------- #
def test_statuses_follow_the_diagram_and_are_saved(db):
    world = World(db, sandbox=FakeSandbox(broken_until("code", 2)))
    run = world.run()
    assert run.status_history == [
        "generating", "reviewing", "running", "healing",
        "generating", "reviewing", "running", "awaiting_approval",
    ]
    saved = StoryRunRepository(db).get(run.run_id)
    assert (saved.status, saved.heals_used, saved.max_heals) == ("awaiting_approval", 1, 2)
    assert [r.run_id for r in StoryRunRepository(db).list(KEY)] == [run.run_id]


def test_state_is_saved_during_the_run(db):
    """If the server stops in the sandbox, the heals used are still known."""

    class CrashingSandbox(FakeSandbox):
        def run(self, *args):
            if self.calls:
                raise KeyboardInterrupt
            return super().run(*args)

    world = World(db, sandbox=CrashingSandbox(broken_until("code", 99)))
    with pytest.raises(KeyboardInterrupt):
        world.run()
    [saved] = StoryRunRepository(db).list(KEY)
    assert (saved.status, saved.heals_used) == ("running", 1)


def test_uses_the_settings_and_the_recommended_heals(db):
    config = Config(threshold=0.95, pass_runs=1, max_reruns=1, max_heals_default=1)
    run = World(db, config=config).run()  # every score is 0.9
    assert (run.status, run.max_heals, run.heals_used) == ("escalated", 2, 2)


def test_a_score_equal_to_the_threshold_passes(db):
    config = Config(threshold=0.9, pass_runs=1, max_reruns=1, max_heals_default=1)
    assert World(db, config=config).run().heals_used == 0


def test_both_tracks_low_use_two_heals(db):
    run = World(db, reviewer=FakeReviewer(low=["tests v1", "code v1"])).run(max_heals=2)
    assert run.status == "awaiting_approval"
    assert run.healed_tracks == ["tests", "code"]
    assert run.heals_used == 2


def test_both_tracks_low_with_one_heal_left_escalates_without_wasting_it(db):
    world = World(db, reviewer=FakeReviewer(low=["tests v1", "code v1"]))
    run = world.run(max_heals=1)
    assert (run.status, run.heals_used, run.healed_tracks) == ("escalated", 0, [])
    assert (world.tests.version, world.code.version) == (1, 1)


def test_low_score_never_reaches_the_sandbox(db):
    world = World(db, reviewer=FakeReviewer(low=["code"]))
    assert world.run().status == "escalated"
    assert world.sandbox.calls == []


def test_zero_heals_escalates_on_the_first_failure(db):
    run = World(db, sandbox=FakeSandbox(broken_until("code", 2))).run(max_heals=0)
    assert (run.status, run.heals_used) == ("escalated", 0)
    assert "No heals left" in run.escalation_reason


def test_low_score_feedback_goes_only_to_its_track(db):
    world = World(db, reviewer=FakeReviewer(low=["tests v1"]))
    world.run()
    assert world.tests.briefs[1].feedback == ["AC3 is not covered."]
    assert all(brief.feedback == [] for brief in world.code.briefs)


def test_feedback_history_is_loaded_into_the_brief(db):
    world = World(db)
    FeedbackRepository(db).add(
        Feedback(story_key=KEY, source="team_lead", track="code", text="Use decimals.")
    )
    world.run()
    assert world.code.briefs[0].feedback == ["Use decimals."]
    assert world.tests.briefs[0].feedback == []


def test_a_story_can_be_verified_again(db):
    world = World(db, sandbox=FakeSandbox(broken_until("code", 2)))
    world.run()
    world.run()
    numbers = [result.run_number for result in RunRepository(db).list(KEY)]
    assert numbers == list(range(1, 10))  # 6 runs, then 3 more, no clash


# --------------------------------------------------------------------------- #
# Track independence
# --------------------------------------------------------------------------- #
def test_briefs_never_contain_the_other_track(db):
    class LeakyTriage(FakeTriage):
        def classify(self, story, failure, tests, code, run_results):
            result = super().classify(story, failure, tests, code, run_results)
            return result.model_copy(
                update={"reason": f"Wrong. Tests: {tests}\nCode: {code}\n```py\nx = 1\n```"}
            )

    world = World(db, triage=LeakyTriage(), sandbox=FakeSandbox(broken_until("code", 2)))
    world.run()
    [feedback] = world.code.briefs[1].feedback
    assert "tests v1 written by" not in feedback
    assert "x = 1" not in feedback
    assert "Wrong." in feedback


def test_a_heal_gets_only_its_own_previous_file(db):
    world = World(db, sandbox=FakeSandbox(broken_until("code", 2)))
    world.run()
    first, second = world.code.briefs
    assert first.previous_output == ""
    assert second.previous_output.startswith("code v1")
    assert second.story_title == "Cart total"


def test_build_brief_drops_feedback_of_the_other_track():
    story = Story(key=KEY, title="t", acceptance_criteria=[" AC1 ", "", "AC2"])
    feedback = [
        Feedback(story_key=KEY, source="triage", track="tests", text="for tests"),
        Feedback(story_key=KEY, source="triage", track="code", text="for code"),
    ]
    brief = build_brief(story, "tests", feedback, "def total(prices): ...")
    assert brief.acceptance_criteria == ["AC1", "AC2"]
    assert brief.feedback == ["for tests"]
    assert brief.interface_skeleton == "def total(prices): ..."


def test_clean_feedback_keeps_the_shared_interface():
    code = "def total(prices):\n    return sum(prices) + 1\n"
    text = "def total(prices): is wrong because of return sum(prices) + 1"
    assert (
        clean_feedback(text, code, "def total(prices):")
        == "def total(prices): is wrong because of [removed]"
    )


# --------------------------------------------------------------------------- #
# Selection
# --------------------------------------------------------------------------- #
def _candidate(model, score, content):
    return (
        Score(story_key=KEY, track="code", model=model, score=score),
        GeneratedOutput(story_key=KEY, track="code", model=model, content=content),
    )


def test_the_higher_score_wins_then_the_simpler_then_a():
    simple, branchy = "x = 1", "if a and b:\n    x = 1"

    def winner(a, b):
        return select_best([_candidate("A", *a), _candidate("B", *b)])[1].model

    assert winner((0.8, simple), (0.9, branchy)) == "B"
    assert winner((0.9, branchy), (0.9, simple)) == "B"
    assert winner((0.9, simple), (0.9, simple)) == "A"
    assert complexity("notification = order") == (0, 1)  # "if" and "or" inside words


# --------------------------------------------------------------------------- #
# Parts that fail
# --------------------------------------------------------------------------- #
def test_one_failing_model_only_loses_its_candidate(db):
    run = World(db, code=FakeGenerator("code", failing_models=("A",))).run()
    assert run.status == "awaiting_approval"
    assert run.code.model == "B"


def test_no_valid_candidate_uses_a_heal(db):
    world = World(db, code=FakeGenerator("code", failing_models=("A", "B")))
    run = world.run(max_heals=1)
    assert (run.status, run.heals_used) == ("escalated", 1)
    assert world.code.briefs[1].feedback == ["No valid output was generated. Please retry."]


@pytest.mark.parametrize("change", [{"content": "  "}, {"track": "tests"}, {"model": "B"}])
def test_invalid_outputs_are_refused(db, change):
    class WrongModelA(FakeGenerator):
        def generate(self, brief, model):
            output = super().generate(brief, model)
            return output.model_copy(update=change) if model == "A" else output

    run = World(db, code=WrongModelA("code")).run()
    assert (run.status, run.code.model, run.code.track) == ("awaiting_approval", "B", "code")


@pytest.mark.parametrize("part", ["reviewer", "sandbox", "triage"])
def test_a_failing_part_escalates_with_the_reason(db, part):
    class Broken:
        def fail(self, *args, **kwargs):
            raise AgentError(f"{part} is down")

        score = run = classify = fail

    parts = {"sandbox": FakeSandbox(broken_until("code", 2)), part: Broken()}
    run = World(db, **parts).run()
    assert (run.status, run.escalation_reason) == ("escalated", f"{part} is down")


def test_flaky_without_a_culprit_escalates(db):
    class UnsureTriage:
        def classify(self, story, failure, tests, code, run_results):
            return TriageResult(failure=failure, category="flaky")

    run = World(db, triage=UnsureTriage(), sandbox=FakeSandbox(broken_until("code", 2))).run()
    assert (run.status, run.heals_used) == ("escalated", 0)
    assert "flaky" in run.escalation_reason


def test_environment_failure_found_by_triage_is_rerun_without_a_heal(db):
    class EnvironmentTriage:
        def classify(self, story, failure, tests, code, run_results):
            return TriageResult(failure=failure, category="environment")

    world = World(db, triage=EnvironmentTriage(), sandbox=FakeSandbox(broken_until("code", 99)))
    run = world.run()
    assert (run.status, run.heals_used, run.reruns_used) == ("escalated", 0, 3)
    assert len(world.sandbox.calls) == 4  # the first try and max_reruns more


def test_a_failed_run_without_a_named_test_is_still_triaged(db):
    class SilentSandbox(FakeSandbox):
        def run(self, *args):
            return [r.model_copy(update={"failures": []}) for r in super().run(*args)]

    run = World(db, sandbox=SilentSandbox(broken_until("code", 2))).run()
    assert run.triage_results[0].failure.test_name == "(whole run)"
    assert run.healed_tracks == ["code"]


def test_story_problems_are_reported_before_anything_runs(db):
    world = World(db, story=Story(key="KAN-9", title="Empty", acceptance_criteria=["  "]))
    with pytest.raises(MissingCriteriaError, match="KAN-9"):
        world.run()
    with pytest.raises(NotFoundError):
        world.designer.run("KAN-404")
    assert StoryRunRepository(db).list("KAN-9") == []


def test_only_a_waiting_story_can_be_approved(db):
    world = World(db, reviewer=FakeReviewer(low=["code"]))
    escalated = world.run()
    with pytest.raises(ValueError, match="escalated"):
        world.designer.approve(escalated.run_id)
    with pytest.raises(NotFoundError):
        world.designer.approve("missing")


# --------------------------------------------------------------------------- #
# Artifacts
# --------------------------------------------------------------------------- #
def test_a_verified_story_saves_outputs_and_the_report(db):
    World(db).run()
    names = [a.file_path.rsplit("/", 1)[1] for a in list_artifacts(KEY)]
    assert names == ["tests_1.py", "code_1.py", "log_1.log", "report_1.json", "report_1.md"]


def test_an_escalated_story_saves_outputs_and_the_reason_but_no_report(db, artifacts_dir):
    World(db, sandbox=FakeSandbox(lambda tests, code, run: "ENV")).run()
    assert [a.kind for a in list_artifacts(KEY)] == ["tests", "code", "log"]
    log = (artifacts_dir / KEY / "log_1.log").read_text(encoding="utf-8")
    assert "Escalated: The sandbox finished 0 of 3 runs" in log


# --------------------------------------------------------------------------- #
# With the other parts of the repo
# --------------------------------------------------------------------------- #
def test_a_story_synced_through_the_api_can_be_verified(client, lead_token, db):
    """Task 1's login and Story API, then the Designer, on the same database."""
    app.dependency_overrides[get_story_fetcher] = lambda: fake_fetch_stories
    sync = client.post(
        "/stories/sync", json={"project_key": "KAN"}, headers=auth_header(lead_token)
    ).json()
    designer = Designer(
        db,
        test_generator=FakeGenerator("tests"),
        code_generator=FakeGenerator("code"),
        reviewer=FakeReviewer(),
        sandbox=FakeSandbox(),
        triage=FakeTriage(),
    )
    for key in sync["keys"]:
        run = designer.run(key, site_id=sync["site_id"])
        assert (run.status, run.max_heals) == ("awaiting_approval", 2)
    settings = client.get("/config", headers=auth_header(lead_token)).json()
    assert (settings["threshold"], settings["max_reruns"]) == (0.8, 3)


def test_real_buggy_code_is_healed_by_real_pytest_runs(db, tmp_path):
    """TC-008's boundary bug: a 5 kg cart must cost $12, not $5."""
    tests = (
        "import pytest\n"
        "from solution import shipping_fee\n\n"
        "@pytest.mark.parametrize('kg, fee', [(4.9, 5), (5, 12), (20, 12), (20.1, 0)])\n"
        "def test_fee(kg, fee):\n"
        "    assert shipping_fee(kg) == fee\n"
    )
    code = (
        "def shipping_fee(kg):\n"
        "    if kg {} 5:\n"
        "        return 5\n"
        "    return 12 if kg <= 20 else 0\n"
    )

    class Author(FakeGenerator):
        def generate(self, brief, model):
            output = super().generate(brief, model)
            sign = "<=" if self.version == 1 else "<"
            content = tests if self.track == "tests" else code.format(sign)
            return output.model_copy(update={"content": content})

    class LocalSandbox:
        def run(self, story_key, code, tests, pass_runs, max_reruns):
            folder = tmp_path / f"sandbox-{len(list(tmp_path.iterdir()))}"
            folder.mkdir()
            (folder / "solution.py").write_text(code)
            (folder / "test_solution.py").write_text(tests)
            results = []
            for number in range(1, pass_runs + 1):
                done = subprocess.run(
                    [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(folder)],
                    capture_output=True, text=True, timeout=60, cwd=folder,
                )
                failures = [
                    Failure(test_name=line.split("::")[1].split(" ")[0], message="wrong code")
                    for line in done.stdout.splitlines()
                    if line.startswith("FAILED")
                ]
                results.append(
                    RunResult(
                        story_key=story_key, run_number=number,
                        passed=done.returncode == 0, failures=failures,
                    )
                )
            return results

    world = World(db, tests=Author("tests"), code=Author("code"), sandbox=LocalSandbox())
    run = world.run()
    assert run.status == "awaiting_approval"
    assert run.healed_tracks == ["code"]
    assert [t.failure.test_name for t in run.triage_results] == ["test_fee[5-12]"]
    assert [r.passed for r in run.run_results] == [False] * 3 + [True] * 3
    assert "kg < 5" in run.code.content
