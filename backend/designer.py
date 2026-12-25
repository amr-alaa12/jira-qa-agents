"""The Designer: takes one story through the whole pipeline.

    generate (A and B, both tracks) -> review (keep the best) -> threshold?
      -> run in the sandbox -> triage failures -> heal the failed track only
      -> evidence report -> awaiting approval

The Designer holds the story and all its feedback, and it is the only part
that talks to the others: the generators, the Reviewer, the Sandbox and Triage
never call each other. They are passed in, so tests use fakes now and Round 2
plugs in the real ones without changing this file.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from typing import Protocol, get_args

from pymongo.database import Database

from backend.artifacts import save_artifact
from backend.domain import Feedback
from backend.evidence_report import build_evidence_report, run_outcome, save_evidence_report
from backend.heal_control import decide, recommend_max_heals, track_to_heal
from backend.repositories import (
    ArtifactRepository,
    ConfigRepository,
    FeedbackRepository,
    NotFoundError,
    RunRepository,
    StoryRepository,
)
from backend.schemas import (
    Brief,
    Failure,
    GeneratedOutput,
    ModelName,
    RunResult,
    Score,
    Story,
    StoryRun,
    StoryStatus,
    Track,
    TriageResult,
)
from backend.story_runs import StoryRunRepository

TRACKS: tuple[Track, ...] = get_args(Track)
MODELS: tuple[ModelName, ...] = get_args(ModelName)


# --------------------------------------------------------------------------- #
# The parts the Designer calls
# --------------------------------------------------------------------------- #
class AgentError(Exception):
    """A part could not do its job (for example, the model did not answer).

    A generator that raises it only loses its candidate. From any other part
    it escalates the story, because the pipeline cannot continue safely.
    """


class Generator(Protocol):
    """Writes the tests or the code (one object per track, Round 2)."""

    def generate(self, brief: Brief, model: ModelName) -> GeneratedOutput: ...


class Reviewer(Protocol):
    """Model C: scores one candidate against the acceptance criteria."""

    def score(self, story: Story, candidate: GeneratedOutput) -> Score: ...


class Sandbox(Protocol):
    """Task 5's Sandbox Runner.

    Returns every attempt. Attempts that hit an environment error are marked
    with ``environment_error`` and re-run by the Sandbox up to ``max_reruns``
    times, so a healthy sandbox returns ``pass_runs`` runs without that mark.
    """

    def run(
        self, story_key: str, code: str, tests: str, pass_runs: int, max_reruns: int
    ) -> list[RunResult]: ...


class Triage(Protocol):
    """Model D: classifies one failure. ``run_results`` shows if it is flaky."""

    def classify(
        self,
        story: Story,
        failure: Failure,
        tests: str,
        code: str,
        run_results: list[RunResult],
    ) -> TriageResult: ...


class MissingCriteriaError(ValueError):
    """The story has no acceptance criteria, so there is nothing to verify."""


class _Escalate(Exception):
    """Internal: stop the pipeline and hand the story to a human."""


# --------------------------------------------------------------------------- #
# Designer
# --------------------------------------------------------------------------- #
class Designer:
    def __init__(
        self,
        db: Database,
        *,
        test_generator: Generator,
        code_generator: Generator,
        reviewer: Reviewer,
        sandbox: Sandbox,
        triage: Triage,
    ) -> None:
        self._generators: dict[Track, Generator] = {
            "tests": test_generator,
            "code": code_generator,
        }
        self._reviewer = reviewer
        self._sandbox = sandbox
        self._triage = triage
        self._stories = StoryRepository(db)
        self._feedback = FeedbackRepository(db)
        self._runs = RunRepository(db)
        self._artifacts = ArtifactRepository(db)
        self._config = ConfigRepository(db)
        self._story_runs = StoryRunRepository(db)

    def run(
        self,
        story_key: str,
        *,
        site_id: str | None = None,
        interface_skeleton: str = "",
        max_heals: int | None = None,
    ) -> StoryRun:
        """Verify one story. Ends as ``awaiting_approval`` or ``escalated``.

        ``interface_skeleton`` is the class and function signatures given to
        both tracks, so tests and code written separately fit together.
        ``max_heals`` overrides the recommended limit.
        """
        story = self._stories.get(story_key, site_id)
        if story is None:
            raise NotFoundError(f"Story {story_key} not found.")
        if not any(criterion.strip() for criterion in story.acceptance_criteria):
            raise MissingCriteriaError(
                f"{story_key} has no acceptance criteria. Add them in Jira and sync again."
            )
        config = self._config.get()
        if max_heals is None:
            max_heals = recommend_max_heals(story, config.max_heals_default)
        run = StoryRun(run_id=uuid.uuid4().hex, story_key=story_key, max_heals=max_heals)

        try:
            pending = list(TRACKS)
            while pending:
                problems = self._generate_and_review(
                    run, story, pending, interface_skeleton, config.threshold
                )
                source = "reviewer"
                if not problems:
                    problems = self._execute(run, story, config.pass_runs, config.max_reruns)
                    source = "triage"
                for track, text in problems.items():
                    self._record_feedback(run, track, source, text, interface_skeleton)
                pending = self._heal(run, problems)
        except (_Escalate, AgentError) as reason:
            run.escalation_reason = str(reason)
            self._save_outputs(run)
            return self._set_status(run, "escalated")

        self._save_outputs(run)
        save_evidence_report(build_evidence_report(run), repository=self._artifacts)
        return self._set_status(run, "awaiting_approval")

    def approve(self, run_id: str) -> StoryRun:
        """The human expert accepts the evidence: the story is passed.

        Rejecting with feedback is part of the human approval step (Round 2).
        """
        run = self._story_runs.get(run_id)
        if run is None:
            raise NotFoundError(f"Run {run_id} not found.")
        if run.status != "awaiting_approval":
            raise ValueError(f"Only a story awaiting approval can pass, not {run.status!r}.")
        return self._set_status(run, "passed")

    # -- generation and review -------------------------------------------- #
    def _generate_and_review(
        self,
        run: StoryRun,
        story: Story,
        tracks: Iterable[Track],
        interface_skeleton: str,
        threshold: float,
    ) -> dict[Track, str]:
        """New T* and/or C*. Returns the feedback of each track that is too low."""
        self._set_status(run, "generating")
        candidates: dict[Track, list[GeneratedOutput]] = {}
        errors: dict[Track, list[str]] = {}
        for track in tracks:
            previous = run.tests if track == "tests" else run.code
            brief = build_brief(
                story,
                track,
                self._feedback.list(story.key, track),
                interface_skeleton,
                previous_output=previous.content if previous else "",
            )
            candidates[track], errors[track] = [], []
            for model in MODELS:
                try:
                    candidates[track].append(self._generate(brief, model))
                except AgentError as error:
                    errors[track].append(f"Model {model}: {error}")

        self._set_status(run, "reviewing")
        problems: dict[Track, str] = {}
        for track, outputs in candidates.items():
            if not outputs:
                problems[track] = "No valid output was generated. " + " ".join(errors[track])
                continue
            scored = [(self._reviewer.score(story, output), output) for output in outputs]
            run.scores.extend(score for score, _ in scored)
            score, best = select_best(scored)
            if track == "tests":
                run.tests = best
            else:
                run.code = best
            if score.score < threshold:
                problems[track] = score.feedback or (
                    f"The score {score.score:.2f} is below the threshold {threshold:.2f}."
                )
        return problems

    def _generate(self, brief: Brief, model: ModelName) -> GeneratedOutput:
        output = self._generators[brief.track].generate(brief, model)
        expected = (brief.story_key, brief.track, model)
        if (output.story_key, output.track, output.model) != expected:
            raise AgentError("the output does not belong to this brief.")
        if not output.content.strip():
            raise AgentError("the output is empty.")
        return output

    # -- execution and triage --------------------------------------------- #
    def _execute(
        self, run: StoryRun, story: Story, pass_runs: int, max_reruns: int
    ) -> dict[Track, str]:
        """Run T* against C*. Returns the feedback of each track to heal."""
        assert run.tests is not None and run.code is not None
        tests, code = run.tests.content, run.code.content
        reruns = 0
        while True:
            self._set_status(run, "running")
            results = self._store_runs(
                run, self._sandbox.run(story.key, code, tests, pass_runs, max_reruns)
            )
            broken = [result for result in results if result.environment_error]
            finished = [result for result in results if not result.environment_error]
            run.triage_results.extend(_environment_result(result) for result in broken)
            if len(finished) < pass_runs:
                run.reruns_used += max(len(broken) - 1, 0)
                raise _Escalate(
                    f"The sandbox finished {len(finished)} of {pass_runs} runs. "
                    "This is an environment problem, not a problem in the tests or the code."
                )
            run.reruns_used += len(broken)

            triaged = [
                self._triage.classify(story, failure, tests, code, finished)
                for failure in _distinct_failures(finished)
            ]
            run.triage_results.extend(triaged)
            if not triaged:
                return {}
            problems = _problems_by_track(triaged)
            if problems:
                return problems
            if any(result.category == "flaky" for result in triaged):
                raise _Escalate(
                    "A test is flaky and Triage could not tell whether the tests or the "
                    "code cause it."
                )
            # Triage found an environment failure that the Sandbox did not mark.
            if reruns >= max_reruns:
                raise _Escalate(f"The environment still fails after {max_reruns} re-runs.")
            reruns += 1
            run.reruns_used += 1

    def _store_runs(self, run: StoryRun, results: list[RunResult]) -> list[RunResult]:
        """Save the runs, numbered after the story's earlier ones.

        The Sandbox starts from run 1 every time it is called, but a story is
        run again after each heal and every saved run needs its own number.
        """
        earlier = self._runs.list(run.story_key)
        number = earlier[-1].run_number if earlier else 0
        stored = [
            self._runs.add(
                result.model_copy(update={"story_key": run.story_key, "run_number": number + i})
            )
            for i, result in enumerate(results, start=1)
        ]
        run.run_results.extend(stored)
        return stored

    # -- healing ----------------------------------------------------------- #
    def _heal(self, run: StoryRun, problems: dict[Track, str]) -> list[Track]:
        """The tracks to generate again; each one uses one heal."""
        if not problems:
            return []
        used = run.heals_used
        for track in problems:
            decision = decide(used, run.max_heals, track)
            if decision.escalate:
                raise _Escalate(
                    f"No heals left for the {track} track "
                    f"({run.heals_used} of {run.max_heals} used)."
                )
            used = decision.heals_used
        run.heals_used = used
        run.healed_tracks.extend(problems)
        self._set_status(run, "healing")
        return list(problems)

    def _record_feedback(
        self, run: StoryRun, track: Track, source: str, text: str, interface_skeleton: str
    ) -> None:
        other = run.code if track == "tests" else run.tests
        self._feedback.add(
            Feedback(
                story_key=run.story_key,
                source=source,
                track=track,
                text=clean_feedback(text, other.content if other else "", interface_skeleton),
            )
        )

    # -- state and outputs ------------------------------------------------- #
    def _set_status(self, run: StoryRun, status: StoryStatus) -> StoryRun:
        run.status = status
        run.status_history.append(status)
        saved = self._story_runs.save(run)
        run.created_at, run.updated_at = saved.created_at, saved.updated_at
        return run

    def _save_outputs(self, run: StoryRun) -> None:
        for kind, output in (("tests", run.tests), ("code", run.code)):
            if output is not None:
                save_artifact(run.story_key, kind, output.content, repository=self._artifacts)
        save_artifact(run.story_key, "log", run_log(run), repository=self._artifacts)


# --------------------------------------------------------------------------- #
# Track independence
# --------------------------------------------------------------------------- #
def build_brief(
    story: Story,
    track: Track,
    feedback: Iterable[Feedback],
    interface_skeleton: str = "",
    previous_output: str = "",
) -> Brief:
    """The brief of one track: the story and that track's own feedback and file.

    ``previous_output`` must be the same track's last file, never the other's.
    """
    return Brief(
        story_key=story.key,
        track=track,
        story_title=story.title,
        story_description=story.description,
        acceptance_criteria=[c.strip() for c in story.acceptance_criteria if c.strip()],
        interface_skeleton=interface_skeleton,
        feedback=[item.text for item in feedback if item.track == track],
        previous_output=previous_output,
    )


_FENCED_BLOCK = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_REMOVED = "[removed]"
_SHORTEST_COPIED_LINE = 10  # shorter lines, like "return x", also occur in prose


def clean_feedback(text: str, other_track: str, interface_skeleton: str = "") -> str:
    """Remove the other track's work from feedback.

    Triage sees both the tests and the code, so its reason may quote the wrong
    one. Code blocks, and lines copied from the other track's file, are
    removed. Lines of the interface skeleton stay: both tracks have it.
    """
    text = _FENCED_BLOCK.sub(_REMOVED, text)
    shared = {line.strip() for line in interface_skeleton.splitlines()}
    copied = {line.strip() for line in other_track.splitlines()} - shared
    for line in sorted(copied, key=len, reverse=True):
        if len(line) >= _SHORTEST_COPIED_LINE:
            text = text.replace(line, _REMOVED)
    return text.strip()


# --------------------------------------------------------------------------- #
# Selection
# --------------------------------------------------------------------------- #
def select_best(
    scored: list[tuple[Score, GeneratedOutput]],
) -> tuple[Score, GeneratedOutput]:
    """The higher score wins; on a tie, the simpler output; then Model A."""
    return min(scored, key=lambda item: (-item[0].score, complexity(item[1].content)))


_BRANCH = re.compile(r"\b(?:if|elif|for|while|except|catch|case|and|or)\b|&&|\|\|")


def complexity(content: str) -> tuple[int, int]:
    """Branches, then non-empty lines. An estimate that works for any language."""
    lines = sum(1 for line in content.splitlines() if line.strip())
    return len(_BRANCH.findall(content)), lines


# --------------------------------------------------------------------------- #
# Reading run and triage results
# --------------------------------------------------------------------------- #
def _distinct_failures(results: list[RunResult]) -> list[Failure]:
    """Each failing test once: a real bug fails in every run the same way."""
    failures: dict[str, Failure] = {}
    for result in results:
        found = result.failures
        if not found and not result.passed:
            found = [_unnamed_failure("The run failed without naming a test.")]
        for failure in found:
            failures.setdefault(failure.test_name, failure)
    return list(failures.values())


def _environment_result(result: RunResult) -> TriageResult:
    """The Sandbox already knows this was the environment; no model is needed."""
    failure = result.failures[0] if result.failures else _unnamed_failure("Environment error.")
    return TriageResult(
        failure=failure, category="environment", reason="Reported by the Sandbox."
    )


def _unnamed_failure(message: str) -> Failure:
    return Failure(test_name="(whole run)", message=message)


def _problems_by_track(triaged: list[TriageResult]) -> dict[Track, str]:
    reasons: dict[Track, list[str]] = {}
    for result in triaged:
        track = track_to_heal(result)
        if track is not None:
            reason = result.reason or f"Triage: {result.category.replace('_', ' ')}."
            reasons.setdefault(track, []).append(reason)
    return {track: "\n".join(dict.fromkeys(reasons[track])) for track in TRACKS if track in reasons}


def run_log(run: StoryRun) -> str:
    """A readable log of the whole verification, saved as the log artifact."""
    lines = [
        f"Story {run.story_key}, run {run.run_id}",
        f"Heals used: {run.heals_used} of {run.max_heals}",
    ]
    if run.escalation_reason:
        lines.append(f"Escalated: {run.escalation_reason}")
    for result in run.run_results:
        lines += ["", f"Run {result.run_number}: {run_outcome(result)}"]
        if result.log_path:
            lines.append(f"  Full log: {result.log_path}")
        for failure in result.failures:
            lines.append(f"  {failure.test_name}: {failure.message}")
            lines += [f"    {line}" for line in failure.traceback.splitlines()]
    for triage in run.triage_results:
        lines += ["", f"Triage: {triage.failure.test_name}: {triage.category}. {triage.reason}"]
    return "\n".join(lines) + "\n"
