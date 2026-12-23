"""The scenarios dataset as ``Scenario`` models, for the tests of Task 2.

Uses Task 3's loader when it exists. Until then it reads Ahmed's Excel file.
"""

from __future__ import annotations

from pathlib import Path

import openpyxl

from backend.schemas import Scenario, Story

DATASETS = Path(__file__).resolve().parent.parent / "datasets"
EXCEL = DATASETS / "scenarios" / "Jira_UI_Automation_Test_Cases_Dataset.xlsx"


def load_scenarios() -> list[Scenario]:
    if not (DATASETS / "loader.py").exists():
        return _read_excel()
    from datasets.loader import load_scenarios as task_3_loader

    return task_3_loader()


def _read_excel() -> list[Scenario]:
    sheet = openpyxl.load_workbook(EXCEL, read_only=True)["Test_Cases_Dataset"]
    header, *rows = sheet.iter_rows(values_only=True)
    return [_scenario(dict(zip(header, row))) for row in rows if row[0]]


def _scenario(row: dict) -> Scenario:
    category = row["expected_triage_category"]
    track = row["expected_healed_track"]
    return Scenario(
        case_id=row["case_id"],
        story=Story(
            key=row["jira_key"],
            title=row["story_title"],
            acceptance_criteria=row["acceptance_criteria"].splitlines(),
            priority=row["priority"],
            story_points=row["story_points"],
        ),
        max_heals=row["max_heals"],
        pass_runs=row["pass_runs"],
        threshold=row["score_threshold"],
        injected_scenario=row["injected_scenario"],
        expected_triage_category=None if category == "none" else category.replace(" ", "_"),
        expected_healed_track={"none": None, "test": "tests", "code": "code"}[track],
        expected_final_status=row["expected_final_status"].lower(),
    )
