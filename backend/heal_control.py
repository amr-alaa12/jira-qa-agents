"""Heal Control: how many heals a story gets, and heal or escalate."""

from __future__ import annotations

from backend.schemas import HealDecision, Story, Track, TriageResult

# recommend_max_heals = the smaller of a base (from size) and a cap (from
# priority).
#
# Base: a bigger story has more places to go wrong, so it gets more attempts.
# (largest number of story points, heals); more points than the last row: 4.
_HEALS_BY_POINTS: tuple[tuple[float, int], ...] = ((1, 1), (3, 2), (5, 3))
_HEALS_FOR_LARGE_STORIES = 4

# Cap: the more critical the story, the sooner a human should see it.
# Priorities that are not listed here (Medium, Low, ...) have no cap.
_CAP_BY_PRIORITY: dict[str, int] = {"highest": 2, "high": 3}

# Checked against the scenarios dataset: it gives the expected max_heals for
# 17 of the 18 cases. The exception is TC-017, which has the same priority and
# points as TC-009 but a lower limit (see tests/test_heal_control.py).

DEFAULT_MAX_HEALS = 3


def recommend_max_heals(story: Story, default: int = DEFAULT_MAX_HEALS) -> int:
    """Recommend a heal limit from the story's points and priority.

    ``default`` (the ``max_heals_default`` setting) is the base for a story
    without story points. The team lead can still override the result.
    """
    points = story.story_points
    if points is None or points <= 0:
        base = default
    else:
        base = next(
            (heals for limit, heals in _HEALS_BY_POINTS if points <= limit),
            _HEALS_FOR_LARGE_STORIES,
        )
    cap = _CAP_BY_PRIORITY.get((story.priority or "").strip().lower())
    return base if cap is None else min(base, cap)


def decide(heals_used: int, max_heals: int, failed_track: Track) -> HealDecision:
    """Allow one heal of ``failed_track``, or escalate when none are left.

    Every failed check and every human rejection asks here, so they all draw
    from the same budget.
    """
    if heals_used >= max_heals:
        return HealDecision(
            heal=False, heals_used=heals_used, max_heals=max_heals, escalate=True
        )
    return HealDecision(
        heal=True,
        heals_used=heals_used + 1,
        max_heals=max_heals,
        track_to_rebrief=failed_track,
    )


def track_to_heal(triage: TriageResult) -> Track | None:
    """The track a triaged failure should heal.

    ``None`` means no heal: an environment failure, or a flaky one where
    Triage could not tell which track is unstable.
    """
    if triage.category == "test_case_issue":
        return "tests"
    if triage.category == "code_bug":
        return "code"
    if triage.category == "flaky":
        return triage.culprit_track
    return None
