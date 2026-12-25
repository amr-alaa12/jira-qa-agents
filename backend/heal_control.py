"""Heal Control: how many heals a story gets, and heal or escalate."""

from __future__ import annotations

from backend.schemas import HealDecision, HealRules, Story, Track, TriageResult

DEFAULT_MAX_HEALS = 3


def recommend_max_heals(
    story: Story, default: int = DEFAULT_MAX_HEALS, rules: HealRules | None = None
) -> int:
    """Recommend a heal limit from the story's points and priority.

    ``default`` (the ``max_heals_default`` setting) is the base for a story
    without story points. ``rules`` is the ``heal_rules`` setting.
    """
    rules = rules or HealRules()
    points = story.story_points
    if points is None or points <= 0:
        base = default
    else:
        base = next(
            (step.heals for step in rules.by_points if points <= step.max_points),
            rules.large_stories,
        )
    priority = (story.priority or "").strip().lower()
    caps = [cap.heals for cap in rules.priority_caps if cap.priority == priority]
    return min([base, *caps])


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
