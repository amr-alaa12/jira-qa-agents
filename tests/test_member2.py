import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from requests.exceptions import ReadTimeout

from backend import artifacts
from backend.sandbox import SandboxRunner
from backend.schemas import Failure, Person, TriageResult
from backend.story_runs import RunChangedError, StoryRunRepository
from tests.test_designer import (
    FakeGenerator,
    FakeReviewer,
    FakeSandbox,
    World,
    broken_until,
)


@pytest.fixture(autouse=True)
def artifacts_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(artifacts, "ARTIFACTS_DIR", tmp_path)


def reject(world, run_id, track, feedback):
    run, tracks = world.designer.reject(
        run_id, Person(id=1, name="Reviewer"), [track], feedback
    )
    return world.designer.execute(run, tracks) if tracks else run


def test_reject_after_review_and_triage_uses_one_budget(db):
    world = World(
        db,
        reviewer=FakeReviewer(["tests v1"]),
        sandbox=FakeSandbox(broken_until("code", 2)),
    )
    original = world.run(max_heals=3, interface_skeleton="def total(prices): ...")
    assert original.heals_used == 2
    run = reject(world, original.run_id, "tests", "Cover a negative value.")
    assert run.healed_tracks == ["tests", "code", "tests"]
    assert run.status == "awaiting_approval" and run.code == original.code
    assert world.tests.briefs[-1].interface_skeleton == original.interface_skeleton
    assert world.tests.briefs[-1].feedback[-1] == "Cover a negative value."
    assert len(run.run_results) == 9
    assert run.tests.version == 3
    assert len(run.candidates) == len(run.scores) == 10
    assert {(c.model, c.version) for c in run.candidates if c.track == "tests"} == {
        (model, version) for model in ("A", "B") for version in (1, 2, 3)
    }
    stopped = reject(world, run.run_id, "code", "Check rounding.")
    assert stopped.status == "escalated" and stopped.heals_used == 3
    assert len(stopped.candidates) == 10
    saved = StoryRunRepository(db).get(run.run_id)
    assert saved.candidates == stopped.candidates
    assert all(event.timestamp.tzinfo for event in saved.events)
    assert {
        "score",
        "selection",
        "classification",
        "heal",
        "approval",
        "execution",
    } <= {e.stage for e in saved.events}


def test_approval_and_rejection_cannot_claim_same_review(db):
    world = World(db)
    run = world.run()
    for track, text in [("code", " "), ("both", "fix")]:
        with pytest.raises(ValueError):
            reject(world, run.run_id, track, text)
    passed = world.designer.approve(run.run_id)
    assert any(d.detail == "approved" for d in passed.events)
    with pytest.raises(RunChangedError):
        StoryRunRepository(db).save(run)
    with pytest.raises(ValueError):
        reject(world, run.run_id, "tests", "Too late")


def test_competitors_get_only_their_own_review_and_previous_output(db):
    class Generator(FakeGenerator):
        def generate(self, brief, model):
            if brief.previous_output:
                assert brief.previous_output.endswith("by " + model)
                assert brief.feedback == ["Fix " + model + " [removed]"]
            return super().generate(brief, model)

    class Reviewer(FakeReviewer):
        def score(self, story, candidate, *, interface_skeleton=""):
            score = super().score(story, candidate, interface_skeleton=interface_skeleton)
            score.feedback = f"Fix {candidate.model} {candidate.content}"
            return score

    world = World(db, code=Generator("code"), reviewer=Reviewer(["code v1"]))
    run = world.run()
    assert run.status == "awaiting_approval"
    new = reject(world, run.run_id, "tests", "Check code v1 written by B")
    assert new.status == "awaiting_approval"
    assert world.tests.briefs[-1].feedback == ["Check [removed]"]


@pytest.mark.parametrize(
    "confidence,expected", [(None, True), (0.49, True), (0.5, False), (1, False)]
)
def test_provisional(confidence, expected):
    result = TriageResult(
        failure=Failure(test_name="test_x"), category="code_bug", confidence=confidence
    )
    assert result.provisional is expected


def containers(*statuses):
    client = Mock()
    attempts = []
    for status in statuses:
        c = Mock()
        if isinstance(status, Exception):
            c.wait.side_effect = status
        else:
            c.wait.return_value = {"StatusCode": status}
        c.logs.return_value = (
            b"FAILED test_solution.py::test_x - assertion" if status == 1 else b"log"
        )
        attempts.append(c)
    client.containers.create.side_effect = attempts
    return client, attempts


def test_sandbox_retries_identical_pair_and_persists_logs(db, tmp_path):
    client, attempts = containers(ReadTimeout(), 0, 0, 0)
    runner = SandboxRunner(client=client, logs=tmp_path, timeout=2)
    run = World(db, sandbox=runner).run()
    assert run.status == "awaiting_approval"
    assert (run.reruns_used, run.heals_used) == (1, 0)
    calls = client.containers.create.call_args_list
    assert len(calls) == 4 and calls[0] == calls[1]
    options = calls[0].kwargs
    assert options["network_mode"] == "none" and options["read_only"]
    assert options["user"] == "10001:10001" and options["cap_drop"] == ["ALL"]
    assert not {"volumes", "mounts", "environment"} & options.keys()
    for result, c in zip(run.run_results, attempts, strict=True):
        assert Path(result.log_path).read_text()
        c.wait.assert_called_once_with(timeout=2)
        c.remove.assert_called_once_with(force=True, v=True)


def test_sandbox_failure_and_persistent_timeout(tmp_path):
    client, _ = containers(1, 124, 124)
    results = SandboxRunner(client=client, logs=tmp_path).run(
        "ABC", "code", "tests", 3, 1
    )
    assert len(results) == 3
    assert results[0].failures[0].test_name == "test_solution.py::test_x"
    assert [r.environment_error for r in results] == [False, True, True]


@pytest.mark.skipif(
    os.getenv("RUN_DOCKER_TESTS") != "1", reason="requires built Linux sandbox image"
)
def test_live_docker(tmp_path):
    runner = SandboxRunner(logs=tmp_path, timeout=15)
    tests = """import solution, socket, os, pytest
def test_isolation():
    assert solution.value == 10
    assert os.getuid() != 0
    assert not os.path.exists('/var/run/docker.sock')
    assert not os.getenv('MONGODB_URI')
    assert set(os.listdir('/sys/class/net')) == {'lo'}
    assert not os.path.exists('/tmp/marker')
    open('/tmp/marker', 'w').close()
"""
    results = runner.run("T", "value = 10", tests, 2, 0)
    assert len(results) == 2 and all(r.passed for r in results)
    assert not runner.run("T", "value = 9", tests, 1, 0)[0].passed
    runner.timeout = 2
    result = runner.run("T", "while True: pass", "import solution", 1, 0)[0]
    assert result.environment_error


def test_triage_replaces_only_environment_slots(db, tmp_path):
    class Infrastructure:
        def classify(self, story, failure, tests, code, run_results):
            return TriageResult(failure=failure, category="environment", confidence=0.8)

    client, _ = containers(0, 1, 0, 0)
    runner = SandboxRunner(client=client, logs=tmp_path)
    run = World(db, sandbox=runner, triage=Infrastructure()).run()
    assert run.status == "awaiting_approval"
    assert len(run.run_results) == 4
    assert run.reruns_used == 1 and run.heals_used == 0
    assert len({str(c) for c in client.containers.create.call_args_list}) == 1


def test_heal_does_not_reset_environment_budget(db, tmp_path):
    client, _ = containers(124, 0, 0, 0, 124, 124, 124)
    world = World(db, sandbox=SandboxRunner(client=client, logs=tmp_path))
    first = world.run()
    run = reject(world, first.run_id, "code", "Fix the validation.")
    assert run.status == "escalated"
    assert run.heals_used == 1 and run.reruns_used == 3
    assert len(run.run_results) == 7
