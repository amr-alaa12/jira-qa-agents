"""Task 2 tests: artifact storage and the evidence report."""

from __future__ import annotations

import pytest

from backend import artifacts
from backend.artifacts import list_artifacts, save_artifact
from backend.db import get_database
from backend.evidence_report import build_evidence_report, save_evidence_report, to_markdown
from backend.repositories import ArtifactRepository
from backend.schemas import (
    EvidenceReport,
    Failure,
    GeneratedOutput,
    RunResult,
    Score,
    StoryRun,
    TriageResult,
)


@pytest.fixture(autouse=True)
def artifacts_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(artifacts, "ARTIFACTS_DIR", tmp_path)
    return tmp_path


def test_saves_the_file_and_records_it(artifacts_dir):
    saved = save_artifact("KAN-1", "code", "x = 'é'\n")
    path = artifacts_dir / "KAN-1" / "code_1.py"
    assert path.read_text(encoding="utf-8") == "x = 'é'\n"
    assert saved.file_path == path.as_posix()
    [listed] = list_artifacts("KAN-1")
    assert (listed.id, listed.kind, listed.file_path) == (saved.id, "code", saved.file_path)


def test_the_content_is_in_the_database_but_not_in_lists():
    saved = save_artifact("KAN-1", "code", "x = 1", site_id="site")
    stored = ArtifactRepository(get_database()).get(saved.id)
    assert (stored.site_id, stored.file_name, stored.content) == ("site", "code_1.py", "x = 1")
    assert list_artifacts("KAN-1")[0].content is None


def test_a_read_only_disk_keeps_the_database_copy(tmp_path, monkeypatch):
    blocked = tmp_path / "file"
    blocked.write_text("not a folder")
    monkeypatch.setattr(artifacts, "ARTIFACTS_DIR", blocked)
    saved = save_artifact("KAN-1", "report", "# Report", extension="md")
    assert (saved.file_path, saved.file_name, saved.content) == ("", "report.md", "# Report")


def test_a_huge_file_is_cut(monkeypatch):
    monkeypatch.setattr(artifacts, "MAX_BYTES", 5)
    assert save_artifact("KAN-1", "log", "éééé").content == "éé" + artifacts._CUT


def test_paths_inside_the_project_are_stored_relative(tmp_path, monkeypatch):
    monkeypatch.setattr(artifacts, "ROOT_DIR", tmp_path)
    assert save_artifact("KAN-1", "log", "ok").file_path == "KAN-1/log_1.log"


def test_never_overwrites_and_lists_per_story():
    first = save_artifact("KAN-1", "tests", "v1")
    second = save_artifact("KAN-1", "tests", "v2")
    save_artifact("KAN-2", "tests", "other story")
    assert first.file_path != second.file_path
    assert [a.id for a in list_artifacts("KAN-1")] == [first.id, second.id]


@pytest.mark.parametrize("key", ["../KAN-1", "a/b", "..", "", "C:\\x", "KAN 1"])
def test_unsafe_story_keys_are_refused(key, artifacts_dir):
    with pytest.raises(ValueError):
        save_artifact(key, "code", "x")
    assert list(artifacts_dir.iterdir()) == []


def test_unknown_kinds_and_unsafe_extensions_are_refused():
    with pytest.raises(ValueError):
        save_artifact("KAN-1", "video", "x")
    with pytest.raises(ValueError):
        save_artifact("KAN-1", "report", "x", extension="../md")


def test_no_file_is_left_when_recording_fails(artifacts_dir):
    class BrokenRepository:
        def add(self, artifact):
            raise RuntimeError("database down")

    with pytest.raises(RuntimeError):
        save_artifact("KAN-1", "code", "x", repository=BrokenRepository())
    assert list((artifacts_dir / "KAN-1").iterdir()) == []


# --------------------------------------------------------------------------- #
# Evidence report
# --------------------------------------------------------------------------- #
def _run() -> StoryRun:
    failure = Failure(test_name="test_total", message="0 != 1")
    return StoryRun(
        run_id="r1",
        story_key="KAN-1",
        max_heals=2,
        heals_used=1,
        tests=GeneratedOutput(story_key="KAN-1", track="tests", model="A", content="TESTS"),
        code=GeneratedOutput(story_key="KAN-1", track="code", model="B", content="CODE"),
        scores=[Score(story_key="KAN-1", track="code", model="B", score=0.9, feedback="a | b\nc")],
        run_results=[
            RunResult(story_key="KAN-1", run_number=1, passed=False, failures=[failure]),
            RunResult(story_key="KAN-1", run_number=2, passed=True, log_path="run_2.log"),
        ],
        triage_results=[TriageResult(failure=failure, category="code_bug", reason="Wrong sum")],
    )


def test_report_is_saved_as_json_and_markdown(artifacts_dir):
    report = build_evidence_report(_run())
    as_json, as_markdown = save_evidence_report(report)
    folder = artifacts_dir / "KAN-1"
    assert EvidenceReport.model_validate_json(
        (folder / "report_1.json").read_text(encoding="utf-8")
    ) == report
    markdown = (folder / "report_1.md").read_text(encoding="utf-8")
    for expected in ("Heals used: 1", "test_total", "code_bug", "Wrong sum", "TESTS", "CODE"):
        assert expected in markdown
    assert [a.id for a in list_artifacts("KAN-1")] == [as_json.id, as_markdown.id]


def test_markdown_survives_pipes_line_breaks_and_backticks():
    report = build_evidence_report(_run())
    report.code = 'DOC = """\n```\nexample\n```\n"""'
    markdown = to_markdown(report)
    assert "| code | B | 0.90 | a \\| b c |" in markdown
    assert "````python\n" + report.code + "\n````" in markdown


def test_no_report_without_selected_outputs():
    with pytest.raises(ValueError):
        build_evidence_report(StoryRun(run_id="r", story_key="KAN-1", max_heals=1))
