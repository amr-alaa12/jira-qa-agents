"""Task 2 tests: the recommended heal limit, and heal or escalate."""

from __future__ import annotations

import pytest

from backend.heal_control import decide, recommend_max_heals, track_to_heal
from backend.schemas import Failure, HealRules, Story, TriageResult
from tests.scenarios import load_scenarios

# TC-009 and TC-017 are both Low priority with 2 points, but expect 2 and 1
# heals, so no rule can match both. TC-017 is lower on purpose, to make the
# heals run out. Ahmed fixes or explains it in Task 4, step 6.
KNOWN_EXCEPTION = "TC-017"


def _story(points=None, priority=None) -> Story:
    return Story(key="KAN-1", title="Story", story_points=points, priority=priority)


@pytest.mark.parametrize(
    "scenario",
    [s for s in load_scenarios() if s.case_id != KNOWN_EXCEPTION],
    ids=lambda s: s.case_id,
)
def test_recommendation_matches_the_scenarios_dataset(scenario):
    assert recommend_max_heals(scenario.story) == scenario.max_heals


@pytest.mark.parametrize(
    ("points", "priority", "expected"),
    [
        (0.5, "Medium", 1),
        (1, "Medium", 1),
        (3, "Medium", 2),
        (5, "Medium", 3),
        (8, "Medium", 4),
        (8, "Low", 4),
        (8, "High", 3),  # capped
        (8, "Highest", 2),  # capped lower
        (1, "Highest", 1),  # a cap never raises the limit
        (8, " hIgHeSt ", 2),
        (8, "Something else", 4),
        (8, None, 4),
    ],
)
def test_size_gives_the_base_and_priority_caps_it(points, priority, expected):
    assert recommend_max_heals(_story(points, priority)) == expected


def test_a_story_without_points_uses_the_default_setting():
    assert recommend_max_heals(_story(), default=4) == 4
    assert recommend_max_heals(_story(points=0), default=4) == 4
    assert recommend_max_heals(_story(priority="Highest"), default=4) == 2


def test_the_rules_can_be_configured():
    rules = HealRules(
        by_points=[{"max_points": 2, "heals": 5}],
        large_stories=9,
        priority_caps=[{"priority": "Critical", "heals": 1}],
    )
    assert recommend_max_heals(_story(2), rules=rules) == 5
    assert recommend_max_heals(_story(3, "Highest"), rules=rules) == 9
    assert recommend_max_heals(_story(3, "critical"), rules=rules) == 1


def test_heal_is_allowed_while_the_budget_lasts():
    decision = decide(heals_used=1, max_heals=2, failed_track="code")
    assert (decision.heal, decision.escalate) == (True, False)
    assert decision.track_to_rebrief == "code"
    assert decision.heals_used == 2


@pytest.mark.parametrize("used", [2, 3])
def test_escalates_when_no_heals_are_left(used):
    decision = decide(heals_used=used, max_heals=2, failed_track="tests")
    assert (decision.heal, decision.escalate) == (False, True)
    assert decision.track_to_rebrief is None
    assert decision.heals_used == used


@pytest.mark.parametrize(
    ("category", "culprit", "expected"),
    [
        ("test_case_issue", None, "tests"),
        ("code_bug", None, "code"),
        ("code_bug", "tests", "code"),  # the category decides
        ("flaky", "tests", "tests"),
        ("flaky", "code", "code"),
        ("flaky", None, None),
        ("environment", None, None),
    ],
)
def test_track_to_heal(category, culprit, expected):
    triage = TriageResult(
        failure=Failure(test_name="test_x"), category=category, culprit_track=culprit
    )
    assert track_to_heal(triage) == expected
