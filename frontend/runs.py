"""The Runs section of a story: start, history, evidence and human decisions."""

from __future__ import annotations

import streamlit as st

from frontend.api_client import ApiClient, ApiError

EXPERT_ROLES = ("human_expert", "admin")
STATUS = {
    "generating": "Writing the code and the tests",
    "reviewing": "Reviewing",
    "running": "Running the tests",
    "healing": "Healing",
    "awaiting_approval": "Waiting for approval",
    "escalated": "Escalated to a human",
    "passed": "Verified",
    "taken_over": "Taken over",
}
IN_PROGRESS = ("generating", "reviewing", "running", "healing")
DECISIONS = {"approved": "Approved", "rejected": "Rejected", "taken_over": "Taken over"}
TRACK_LABELS = {"code": "Code", "tests": "Tests"}
CATEGORIES = {
    "test_case_issue": "Test case issue",
    "code_bug": "Code bug",
    "flaky": "Flaky",
    "environment": "Environment",
}
REFRESH_SECONDS = 5


def show_runs(
    api: ApiClient, story: dict, site_id: str, user: dict, linked: str | None = None
) -> None:
    """``linked`` is the run that a link from Jira opens."""
    key = story["key"]
    try:
        history = api.runs(key, site_id)
    except ApiError as error:
        st.error(str(error))
        return

    show_start(api, key, site_id)
    if not history:
        st.info("No runs yet.")
        return

    by_id = {run["run_id"]: run for run in history}
    if linked and linked not in by_id:
        st.warning("The linked run was not found. These are the other runs of this story.")
    ids = list(by_id)
    # Remembered per newest run, so that a new run is shown at once.
    remember = f"chosen-run-{site_id}-{key}-{ids[0]}"
    previous = st.session_state.get(remember, linked)
    chosen = st.selectbox(
        f"Run history ({len(ids)})",
        ids,
        index=ids.index(previous) if previous in by_id else 0,
        format_func=lambda i: _run_label(by_id[i]),
        # Streamlit keeps showing an old label unless the key changes with it.
        key=f"{remember}-{'-'.join(run['status'] for run in history)}",
    )
    st.session_state[remember] = chosen
    busy = by_id[chosen]["status"] in IN_PROGRESS

    @st.fragment(run_every=REFRESH_SECONDS if busy else None)
    def details() -> None:
        try:
            run = api.run(chosen)
        except ApiError as error:
            st.error(str(error))
            return
        if busy and run["status"] not in IN_PROGRESS:
            st.rerun()
        show_run(api, run, user)

    details()


def show_start(api: ApiClient, key: str, site_id: str) -> None:
    with st.form(f"start-{site_id}-{key}"):
        interface = st.text_input(
            "Interface in solution.py",
            placeholder="def shipping_fee(weight_kg):",
            help="The code and the tests are written separately, so both need the same names.",
        )
        if not st.form_submit_button("Start a run", type="primary"):
            return
    if not interface.strip():
        st.error("Enter the interface first.")
        return
    try:
        api.start_run(key, site_id, interface)
    except ApiError as error:
        st.error(str(error))
    else:
        st.rerun()


def show_run(api: ApiClient, run: dict, user: dict) -> None:
    show_summary(run)
    show_jira_comment(api, run)
    if user["role"] in EXPERT_ROLES:
        show_review(api, run)
    elif run["status"] in ("awaiting_approval", "escalated"):
        st.info("A human expert has to decide about this run.")

    st.markdown("#### Attempts")
    for attempt in run["attempts"]:
        show_attempt(run, attempt)
    if run["tests"] and run["code"]:
        st.markdown("#### Selected files")
        code, tests = st.tabs(["Code", "Tests"])
        code.code(run["code"]["content"], language="python")
        tests.code(run["tests"]["content"], language="python")
    show_files(api, run)


def show_summary(run: dict) -> None:
    status = run["status"]
    text = f"**{STATUS[status]}**"
    if status in IN_PROGRESS:
        text += ". This page refreshes by itself."
    box = {"passed": st.success, "escalated": st.error, "awaiting_approval": st.warning}
    box.get(status, st.info)(text)
    if run["escalation_reason"]:
        st.text(f"Reason: {run['escalation_reason']}")
    started = f"Started {_time(run['created_at'])}"
    if run["started_by"]:
        started += f" by {run['started_by']['name']}"
    st.text(f"{started}. Heals used: {run['heals_used']} of {run['max_heals']}.")
    # Names and feedback are written by people: never read them as Markdown.
    for decision in run["decisions"]:
        line = f"{DECISIONS[decision['action']]} {_time(decision['at'])}"
        if decision["expert"]:
            line += f" by {decision['expert']['name']}"
        if decision["tracks"]:
            line += f" ({', '.join(TRACK_LABELS[t] for t in decision['tracks'])})"
        if decision["feedback"]:
            line += f": {decision['feedback']}"
        st.text(line)


def show_jira_comment(api: ApiClient, run: dict) -> None:
    if run["status"] not in ("passed", "escalated", "taken_over"):
        return
    comment = run["jira_comment"]
    if comment and comment["status"] == "posted":
        st.caption("The outcome was posted to Jira.")
        return
    if comment and comment["status"] == "failed":
        st.warning("The outcome could not be posted to Jira.")
        st.text(comment["error"])
    else:
        st.caption("The outcome is not in Jira yet.")
    if st.button("Post to Jira", key=f"comment-{run['run_id']}"):
        decide(api, run, "jira-comment")


def show_review(api: ApiClient, run: dict) -> None:
    run_id = run["run_id"]
    if run["status"] == "escalated":
        st.markdown("#### Your decision")
        st.write("Taking over means that you finish this story by hand. It cannot be undone.")
        if st.button("Take over", type="primary", key=f"take-{run_id}"):
            decide(api, run, "take-over")
    if run["status"] != "awaiting_approval":
        return
    st.markdown("#### Your decision")
    st.write("Read the evidence below first.")
    if st.button("Approve", type="primary", key=f"approve-{run_id}"):
        decide(api, run, "approve")
    # The number of decisions makes a new, empty form after every rejection.
    with st.form(f"reject-{run_id}-{len(run['decisions'])}"):
        tracks = st.pills(
            "What must be written again?",
            list(TRACK_LABELS),
            selection_mode="multi",
            format_func=TRACK_LABELS.get,
        )
        feedback = st.text_area("What is wrong?", max_chars=10_000)
        left = run["max_heals"] - run["heals_used"]
        st.caption(
            f"Heals left: {left}. Each choice uses one. With too few left, the run is escalated."
        )
        rejected = st.form_submit_button("Reject")
    if rejected:
        if tracks and feedback.strip():
            decide(api, run, "reject", tracks=tracks, feedback=feedback)
        else:
            st.error("Choose what must be written again and say what is wrong.")


def decide(api: ApiClient, run: dict, action: str, **body: object) -> None:
    try:
        api.decide(run["run_id"], action, **body)
    except ApiError as error:
        st.error(str(error))
    else:
        st.rerun()


def show_attempt(run: dict, attempt: dict) -> None:
    results = {result["run_number"]: result for result in run["run_results"]}
    mine = [results[number] for number in attempt["run_numbers"] if number in results]
    written = " and ".join(TRACK_LABELS[t].lower() for t in attempt["tracks"])
    passed = sum(result["passed"] for result in mine)
    outcome = f"{passed} of {len(mine)} test runs passed" if mine else "tests not run"
    with st.expander(f"Attempt {attempt['number']}: wrote {written}, {outcome}"):
        if attempt["scores"]:
            st.markdown("**Scores**")
            st.dataframe(
                [
                    {
                        "Track": TRACK_LABELS[score["track"]],
                        "Model": score["model"],
                        "Score": round(score["score"], 2),
                        "Feedback": score["feedback"],
                    }
                    for score in attempt["scores"]
                ],
                hide_index=True,
            )
        for result in mine:
            for failure in result["failures"]:
                st.markdown(f"**Failure in test run {result['run_number']}**")
                text = f"{failure['test_name']}: {failure['message']}\n{failure['traceback']}"
                st.code(text.strip(), language=None)
        if attempt["triage"]:
            st.markdown("**Cause of the failures**")
            st.dataframe(
                [
                    {
                        "Test": item["test_name"],
                        "Cause": CATEGORIES[item["category"]],
                        "Reason": item["reason"],
                    }
                    for item in attempt["triage"]
                ],
                hide_index=True,
            )
        for track, text in attempt["feedback"].items():
            st.markdown(f"**Feedback for the {TRACK_LABELS[track].lower()}**")
            st.text(text)


def show_files(api: ApiClient, run: dict) -> None:
    if not run["artifact_ids"]:
        return
    st.markdown("#### Files")
    try:
        files = {file["id"]: file for file in api.artifacts(run["run_id"])}
        chosen = st.selectbox(
            "File",
            list(files),
            format_func=lambda i: f"{files[i]['file_name']}, {_time(files[i]['created_at'])}",
            key=f"file-{run['run_id']}-{len(files)}",
        )
        content = api.artifact(run["run_id"], chosen)
    except ApiError as error:
        st.error(str(error))
        return
    name = files[chosen]["file_name"]
    with st.expander(f"Show {name}"):
        st.code(content, language="python" if name.endswith(".py") else None)
    st.download_button(f"Download {name}", content, file_name=name, key=f"download-{chosen}")


def _run_label(run: dict) -> str:
    return f"{_time(run['created_at'])}, {STATUS[run['status']]}"


def _time(value: str) -> str:
    return f"{value[:16].replace('T', ' ')} UTC"
