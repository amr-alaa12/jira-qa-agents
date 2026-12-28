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

from backend.approval import approve, reject_decision, require_status
from backend.artifacts import save_artifact
from backend.domain import Artifact, ArtifactKind, Feedback
from backend.evidence_report import (
    build_evidence_report,
    run_outcome,
    save_evidence_report,
)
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
    Attempt,
    Brief,
    Failure,
    GeneratedOutput,
    ModelName,
    Person,
    RunResult,
    Score,
    StageEvent,
    Story,
    StoryRun,
    StoryStatus,
    Track,
    TriageResult,
    TriageSummary,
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

    def score(self, story: Story, candidate: GeneratedOutput, *,
              interface_skeleton: str = "") -> Score: ...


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


def require_criteria(story: Story) -> None:
    if not any(criterion.strip() for criterion in story.acceptance_criteria):
        raise MissingCriteriaError(
            f"{story.key} has no acceptance criteria. Add them in Jira and sync again."
        )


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

        See ``start`` for the parameters.
        """
        run = self.start(
            story_key,
            site_id=site_id,
            interface_skeleton=interface_skeleton,
            max_heals=max_heals,
        )
        return self.execute(run)

    def start(
        self,
        story_key: str,
        *,
        site_id: str | None = None,
        interface_skeleton: str = "",
        max_heals: int | None = None,
        started_by: Person | None = None,
    ) -> StoryRun:
        """Check the story and save a new run. ``execute`` does the work.

        ``interface_skeleton`` is the class and function signatures given to
        both tracks, so tests and code written separately fit together.
        ``max_heals`` overrides the recommended limit.
        """
        story = self._story(story_key, site_id)
        config = self._config.get()
        if max_heals is None:
            max_heals = recommend_max_heals(
                story, config.max_heals_default, config.heal_rules
            )
        return self._story_runs.save(
            StoryRun(
                run_id=uuid.uuid4().hex,
                site_id=site_id,
                story_key=story_key,
                interface_skeleton=interface_skeleton,
                started_by=started_by,
                story_snapshot=story,
                config_snapshot=config,
                max_heals=max_heals,
            )
        )

    def execute(self, run: StoryRun, tracks: Iterable[Track] = TRACKS) -> StoryRun:
        """Write ``tracks``, then review, run and heal until the run ends.

        Changes ``run`` itself and saves it after every step.
        """
        story = run.story_snapshot or self._story(run.story_key, run.site_id)
        config = run.config_snapshot or self._config.get()
        try:
            pending = list(tracks)
            while pending:
                attempt = Attempt(number=len(run.attempts) + 1, tracks=pending)
                run.attempts.append(attempt)
                problems = self._generate_and_review(
                    run, story, pending, config.threshold
                )
                source = "reviewer"
                if not problems:
                    problems = self._execute(
                        run, story, config.pass_runs, config.max_reruns
                    )
                    source = "triage"
                if source == "triage":
                    for track, text in problems.items():
                        attempt.feedback[track] = self._record_feedback(
                            run, track, source, text, run.interface_skeleton
                        )
                else:
                    attempt.feedback.update(problems)
                pending = self._heal(run, problems)
        except (_Escalate, AgentError) as reason:
            run.escalation_reason = str(reason)
            self._save_outputs(run)
            return self._set_status(run, "escalated")

        self._save_outputs(run)
        report = save_evidence_report(
            build_evidence_report(run), site_id=run.site_id, repository=self._artifacts
        )
        self._remember(run, *report)
        return self._set_status(run, "awaiting_approval")

    def approve(self, run_id: str, expert: Person | None = None) -> StoryRun:
        """The human expert accepts the evidence: the story is passed."""
        return approve(self._story_runs, run_id, expert)

    def reject(
        self, run_id: str, expert: Person, tracks: Iterable[Track], feedback: str
    ) -> tuple[StoryRun, list[Track]]:
        """The human expert sends tracks back, which uses one heal for each.

        Returns the run and the tracks to give to ``execute``; none if the run
        escalated because it has too few heals left.
        """
        wanted = set(tracks)
        problems = {track: feedback.strip() for track in TRACKS if track in wanted}
        if not problems or not feedback.strip():
            raise ValueError("Choose what to write again and say why.")
        run = require_status(self._story_runs, run_id, "awaiting_approval")
        self._story(run.story_key, run.site_id)
        run.events.append(StageEvent(stage="approval", detail="rejected"))
        run.decisions.append(reject_decision(expert, list(problems), feedback.strip()))
        try:
            # Saves the run, so a second decision at the same time stops here.
            pending = self._heal(run, problems)
        except _Escalate as reason:
            run.escalation_reason = f"Rejected by the expert. {reason}"
            self._set_status(run, "escalated")
            pending = []
        for track, text in problems.items():
            self._record_feedback(
                run, track, "human_expert", text, run.interface_skeleton
            )
        return run, pending

    def _story(self, story_key: str, site_id: str | None) -> Story:
        story = self._stories.get(story_key, site_id)
        if story is None:
            raise NotFoundError(f"Story {story_key} not found.")
        require_criteria(story)
        return story

    # -- generation and review -------------------------------------------- #
    def _generate_and_review(
        self,
        run: StoryRun,
        story: Story,
        tracks: Iterable[Track],
        threshold: float,
    ) -> dict[Track, str]:
        """New T* and/or C*. Returns the feedback of each track that is too low."""
        self._set_status(run, "generating")
        interface_skeleton = run.interface_skeleton
        candidates: dict[Track, list[GeneratedOutput]] = {}

        for track in tracks:
            history = [
                item
                for item in self._feedback.list(story.key, track, run.site_id)
                if item.run_id == run.run_id
                or (item.run_id is None and item.source == "team_lead")
            ]
            candidates[track] = []
            version = 1 + max(
                (c.version for c in run.candidates if c.track == track), default=0
            )
            for model in MODELS:
                previous = next(
                    (
                        c
                        for c in reversed(run.candidates)
                        if c.track == track and c.model == model
                    ),
                    None,
                )
                own_history = [item for item in history if item.model in (None, model)]
                brief = build_brief(
                    story,
                    track,
                    own_history,
                    interface_skeleton,
                    previous_output=previous.content if previous else "",
                )
                try:
                    output = self._generate(brief, model).model_copy(
                        update={"version": version}
                    )
                    candidates[track].append(output)
                    run.candidates.append(output)
                except AgentError:
                    # A provider error can include a raw response. Never forward it.
                    run.events.append(
                        StageEvent(
                            stage="generation",
                            track=track,
                            model=model,
                            version=version,
                            detail="No valid output",
                        )
                    )

        self._set_status(run, "reviewing")
        problems: dict[Track, str] = {}
        for track, outputs in candidates.items():
            if not outputs:
                problems[track] = "No valid output was generated. Please retry."
                self._record_feedback(
                    run, track, "reviewer", problems[track], interface_skeleton
                )
                continue
            scored = []
            for output in outputs:
                score = self._reviewer.score(
                    story, output, interface_skeleton=interface_skeleton
                )
                if (score.story_key, score.track, score.model) != (
                    story.key,
                    track,
                    output.model,
                ):
                    raise AgentError("Reviewer returned a score for another candidate.")
                score = score.model_copy(update={"version": output.version})
                scored.append((score, output))
                run.scores.append(score)
                run.attempts[-1].scores.append(score)
                run.events.append(
                    StageEvent(
                        stage="score",
                        track=track,
                        model=output.model,
                        version=output.version,
                        detail=str(score.score),
                    )
                )
            score, best = select_best(scored)
            run.events.append(
                StageEvent(
                    stage="selection",
                    track=track,
                    model=best.model,
                    version=best.version,
                    detail=f"Selected at {score.score}",
                )
            )
            if track == "tests":
                run.tests = best
            else:
                run.code = best
            if score.score < threshold:
                problems[track] = "Below threshold"
                for verdict, candidate in scored:
                    message = (
                        verdict.feedback
                        or f"Score {verdict.score:.2f} below {threshold:.2f}."
                    )
                    self._record_feedback(
                        run,
                        track,
                        "reviewer",
                        message,
                        interface_skeleton,
                        model=candidate.model,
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
        finished: list[RunResult] = []
        slots = list(range(pass_runs))
        while True:
            self._set_status(run, "running")
            remaining = max_reruns - run.reruns_used
            results = self._store_runs(
                run, self._sandbox.run(story.key, code, tests, len(slots), remaining)
            )
            completed = []
            retry = False
            for result in results:
                if retry:
                    run.reruns_used += 1
                    run.events.append(
                        StageEvent(
                            stage="rerun",
                            run_number=result.run_number,
                            detail="Sandbox environment retry",
                        )
                    )
                retry = result.environment_error
                if retry:
                    self._classify(run, _environment_result(result), result.run_number)
                else:
                    completed.append(result)
            if len(completed) != len(slots) or run.reruns_used > max_reruns:
                raise _Escalate(
                    f"The sandbox finished {pass_runs - len(slots) + len(completed)} of {pass_runs} runs. "
                    "Environment retry limit reached."
                )
            if not finished:
                finished = completed
            else:
                for slot, replacement in zip(slots, completed, strict=True):
                    finished[slot] = replacement

            triaged = []
            verdicts: dict[str, TriageResult] = {}
            slots = []
            for index, result in enumerate(finished):
                for failure in _distinct_failures([result]):
                    key = failure.model_dump_json()
                    if key not in verdicts:
                        verdict = self._triage.classify(
                            story, failure, tests, code, finished
                        )
                        verdicts[key] = verdict
                        self._classify(run, verdict, result.run_number)
                        if verdict.needs_human:
                            raise _Escalate(
                                f"Model D requested human review for {failure.test_name} "
                                f"(confidence {verdict.confidence})."
                            )
                        triaged.append(verdict)
                    verdict = verdicts[key]
                    if verdict.category == "environment" and index not in slots:
                        slots.append(index)
            if not slots:
                if any(
                    t.category == "flaky" and t.culprit_track is None for t in triaged
                ):
                    raise _Escalate("A test is flaky and the culprit track is unknown.")
                return _problems_by_track(triaged)
            if run.reruns_used >= max_reruns:
                raise _Escalate(
                    f"The environment still fails after {max_reruns} re-runs."
                )
            run.reruns_used += 1
            run.events.append(
                StageEvent(stage="rerun", detail=f"Retry environment slots {slots}")
            )

    def _classify(self, run: StoryRun, verdict: TriageResult, number: int) -> None:
        self._store_triage(run, [verdict])
        run.events.append(
            StageEvent(
                stage="classification",
                track=track_to_heal(verdict),
                run_number=number,
                detail=f"{verdict.category}, provisional={verdict.provisional}: {verdict.reason}",
            )
        )

    def _store_triage(self, run: StoryRun, results: list[TriageResult]) -> None:
        run.triage_results.extend(results)
        run.attempts[-1].triage.extend(
            TriageSummary(
                test_name=result.failure.test_name,
                category=result.category,
                reason=result.reason,
            )
            for result in results
        )

    def _store_runs(self, run: StoryRun, results: list[RunResult]) -> list[RunResult]:
        """Save the runs, numbered after the story's earlier ones.

        The Sandbox starts from run 1 every time it is called, but a story is
        run again after each heal and every saved run needs its own number.
        """
        earlier = self._runs.list(run.story_key, run.site_id)
        number = earlier[-1].run_number if earlier else 0
        stored = [
            self._runs.add(
                result.model_copy(
                    update={"story_key": run.story_key, "run_number": number + i}
                ),
                run.site_id,
            )
            for i, result in enumerate(results, start=1)
        ]
        run.run_results.extend(stored)
        run.attempts[-1].run_numbers.extend(result.run_number for result in stored)
        for result in stored:
            run.events.append(
                StageEvent(
                    stage="execution",
                    run_number=result.run_number,
                    detail=run_outcome(result),
                )
            )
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
                run.events.append(
                    StageEvent(stage="heal", track=track, detail="budget exhausted")
                )
                raise _Escalate(
                    f"No heals left for the {track} track "
                    f"({run.heals_used} of {run.max_heals} used)."
                )
            used = decision.heals_used
        run.heals_used = used
        run.healed_tracks.extend(problems)
        for i, track in enumerate(problems, start=used - len(problems) + 1):
            run.events.append(
                StageEvent(stage="heal", track=track, detail=f"{i}/{run.max_heals}")
            )
        self._set_status(run, "healing")
        return list(problems)

    def _record_feedback(
        self,
        run: StoryRun,
        track: Track,
        source: str,
        text: str,
        interface_skeleton: str,
        model: ModelName | None = None,
    ) -> str:
        # Shared triage and expert feedback must omit quotes from either candidate,
        # including the losing model and earlier versions of both tracks.
        text = clean_feedback(
            text, "\n".join(c.content for c in run.candidates), interface_skeleton
        )
        run.events.append(
            StageEvent(
                stage="feedback", track=track, model=model, detail=f"{source}: {text}"
            )
        )
        self._feedback.add(
            Feedback(
                site_id=run.site_id,
                story_key=run.story_key,
                source=source,
                track=track,
                text=text,
                run_id=run.run_id,
                model=model,
            )
        )

        return text

    # -- state and outputs ------------------------------------------------- #
    def _set_status(self, run: StoryRun, status: StoryStatus) -> StoryRun:
        run.events.append(StageEvent(stage="status", detail=status))
        return self._story_runs.set_status(run, status)

    def _save_outputs(self, run: StoryRun) -> None:
        for kind, output in (("tests", run.tests), ("code", run.code)):
            if output is not None:
                self._save_file(run, kind, output.content)
        self._save_file(run, "log", run_log(run))

    def _save_file(self, run: StoryRun, kind: ArtifactKind, content: str) -> None:
        self._remember(
            run,
            save_artifact(
                run.story_key,
                kind,
                content,
                site_id=run.site_id,
                repository=self._artifacts,
            ),
        )

    @staticmethod
    def _remember(run: StoryRun, *artifacts: Artifact) -> None:
        run.artifact_ids.extend(
            artifact.id for artifact in artifacts if artifact.id is not None
        )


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


def clean_feedback(text: str, other_track: str, interface_skeleton: str = "") -> str:
    """Remove the other track's work from feedback.

    Triage sees both the tests and the code, so its reason may quote the wrong
    one. Code blocks, and lines copied from the other track's file, are
    removed. Lines of the interface skeleton stay: both tracks have it.
    """
    text = _FENCED_BLOCK.sub(_REMOVED, text)
    text = re.sub(r"`[^`]*`", _REMOVED, text)
    shared = {line.strip() for line in interface_skeleton.splitlines()}
    copied = {line.strip() for line in other_track.splitlines()} - shared
    for line in sorted(copied, key=len, reverse=True):
        if line:
            pattern = r"\s+".join(map(re.escape, line.split()))
            text = re.sub(r"(?<!\w)" + pattern + r"(?!\w)", _REMOVED, text)

    # A quoted fragment may be shorter than its source line.
    def scrub_quote(match):
        fragment = match.group(1).strip()
        if fragment and fragment in other_track and fragment not in interface_skeleton:
            return _REMOVED
        return match.group()

    text = re.sub(r"""["']([^"'\n]+)["']""", scrub_quote, text)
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
    failure = (
        result.failures[0]
        if result.failures
        else _unnamed_failure("Environment error.")
    )
    return TriageResult(
        failure=failure,
        category="environment",
        reason="Reported by the Sandbox.",
        confidence=1.0,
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
    return {
        track: "\n".join(dict.fromkeys(reasons[track]))
        for track in TRACKS
        if track in reasons
    }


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
        lines += [
            "",
            f"Triage: {triage.failure.test_name}: {triage.category}. {triage.reason}",
        ]
    return "\n".join(lines) + "\n"
