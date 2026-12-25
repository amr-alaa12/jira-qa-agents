"""Streamlit front end. Run with: ``streamlit run frontend/app.py``.

Stories, sign-in, runs and Model B's drafts all go through the backend API, which
keeps them in MongoDB. Only the prototype's test case generator runs here.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from frontend.api_client import ApiClient, ApiError  # noqa: E402
from frontend.runs import show_runs  # noqa: E402
from frontend.settings_page import show_settings  # noqa: E402
from prototype.generator.core import generate_test_cases  # noqa: E402
from prototype.model.train_and_predict import predict_category  # noqa: E402

load_dotenv(ROOT / ".env")
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:8501")
SESSION_COOKIE = "qa_session"  # set by the backend at sign-in
SECTIONS = ("Model B drafts", "Runs", "Test cases (prototype)")
TRACKS = {"code": ("Code", "solution.py"), "tests": ("Tests", "test_solution.py")}


def is_valid_python(source: str) -> bool:
    try:
        compile(source, "draft", "exec")
    except (SyntaxError, ValueError):
        return False
    return True


def show_story(story: dict) -> None:
    st.subheader(f"{story['key']}: {story['title'] or 'Untitled story'}")
    st.write(story["description"] or "No description provided.")
    st.markdown("#### Acceptance criteria")
    if not story["acceptance_criteria"]:
        st.warning("This story has no acceptance criteria. Add them in Jira and sync again.")
    for number, criterion in enumerate(story["acceptance_criteria"], start=1):
        st.write(f"**{number}.** {criterion}")


def show_model_b(api: ApiClient, story: dict, site_id: str) -> None:
    key = story["key"]
    try:
        drafts = api.drafts(key, site_id)
    except ApiError as error:
        st.error(str(error))
        return

    interface = st.text_input(
        "Interface in solution.py",
        value=drafts[0]["interface_skeleton"] if drafts else "",
        placeholder="def shipping_fee(weight_kg):",
        help="The function or class to write. The code and the tests are written "
        "separately, so both need the same names.",
        key=f"interface-{site_id}-{key}",
    )
    ready = bool(interface.strip() and story["acceptance_criteria"])
    for column, (track, (label, _)) in zip(st.columns(2), TRACKS.items()):
        if column.button(
            f"Write {label.lower()}",
            type="primary",
            disabled=not ready,
            use_container_width=True,
            key=f"write-{track}",
        ):
            run_model_b(api, key, site_id, track=track, interface_skeleton=interface)

    if not drafts:
        st.info("No drafts yet. Enter the interface, then write the code or the tests.")
        return
    st.warning("Drafts have not been run or reviewed. Check them before you use them.")
    for tab, (track, (label, file_name)) in zip(
        st.tabs([label for label, _ in TRACKS.values()]), TRACKS.items()
    ):
        with tab:
            show_track(api, key, site_id, track, label, file_name, drafts)


def show_track(
    api: ApiClient,
    key: str,
    site_id: str,
    track: str,
    label: str,
    file_name: str,
    drafts: list[dict],
) -> None:
    mine = [draft for draft in drafts if draft["track"] == track]
    if not mine:
        st.info(f"No {label.lower()} yet.")
        return
    by_id = {draft["id"]: draft for draft in mine}
    # Newest first. The key changes with every new draft, so it is shown at once.
    chosen = st.selectbox(
        "Draft",
        list(by_id),
        format_func=lambda i: f"#{i}, {by_id[i]['created_at'][:16].replace('T', ' ')} UTC"
        + (f", fixes #{by_id[i]['fixed_from']}" if by_id[i]["fixed_from"] else ""),
        key=f"draft-{site_id}-{key}-{track}-{mine[0]['id']}",
    )
    draft = by_id[chosen]
    if not is_valid_python(draft["content"]):
        st.error("This draft is not valid Python. It may have been cut off.")
    st.code(draft["content"], language="python")
    st.download_button(
        f"Download {file_name}", draft["content"], file_name=file_name, key=f"download-{track}"
    )
    with st.form(f"fix-{track}-{chosen}"):
        feedback = st.text_area(
            "What should Model B fix?", placeholder="Paste the pytest output or describe the problem."
        )
        if st.form_submit_button("Fix this draft"):
            if feedback.strip():
                run_model_b(
                    api,
                    key,
                    site_id,
                    track=track,
                    interface_skeleton=draft["interface_skeleton"],
                    fix_draft_id=chosen,
                    feedback=feedback,
                )
            else:
                st.error("Describe what to fix first.")


def run_model_b(api: ApiClient, key: str, site_id: str, **body: object) -> None:
    try:
        with st.spinner("Model B is writing. This can take a few minutes..."):
            api.create_draft(key, site_id, **body)
    except ApiError as error:
        st.error(str(error))
    else:
        st.rerun()


def show_test_cases(story: dict) -> None:
    st.caption("Created from each criterion's predicted category, without a language model.")
    state_key = f"cases-{story['key']}"
    if st.button("Generate test cases", type="primary", disabled=not story["acceptance_criteria"]):
        categories = [predict_category(text) for text in story["acceptance_criteria"]]
        st.session_state[state_key] = generate_test_cases(story, categories)
    cases = st.session_state.get(state_key)
    if not cases:
        st.info("No test cases yet.")
        return
    for case in cases:
        with st.expander(f"{case['id']} - {case['title']}"):
            st.caption(f"Category: {case['type']}")
            left, right = st.columns(2)
            left.markdown("**Input**")
            left.write(case.get("input") or "Not provided")
            right.markdown("**Expected output**")
            right.write(case.get("expected") or "Not provided")
            st.markdown("**Steps**")
            for number, step in enumerate(case.get("steps") or [], start=1):
                st.write(f"{number}. {step}")
    st.download_button(
        "Download test cases as JSON",
        data=json.dumps(cases, indent=2, ensure_ascii=False),
        file_name=f"{story['key']}_test_cases.json",
        mime="application/json",
    )


def main() -> None:
    st.set_page_config(page_title="Jira QA Agents", page_icon="🧪", layout="wide")
    css = (Path(__file__).parent / "styles.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    st.title("Jira QA Agents")
    st.caption("Choose a Jira story, let Model B draft its files, or verify it in a run.")
    # A comment in Jira links to one run: ?site=...&story=...&run=...
    link = {name: st.query_params.get(name) for name in ("site", "story", "run")}

    api = ApiClient(BACKEND_URL, st.context.cookies.get(SESSION_COOKIE))
    try:
        user = api.me()
    except ApiError as error:
        if error.status != 401:
            st.error(str(error))
            st.stop()
        st.info("Sign in with your Atlassian account to see your Jira stories.")
        query = urlencode({name: value for name, value in link.items() if value})
        return_to = f"{FRONTEND_URL.rstrip('/')}/?{query}" if query else FRONTEND_URL
        st.link_button("Sign in with Atlassian", api.login_url(return_to), type="primary")
        st.stop()

    with st.sidebar:
        st.write(f"Signed in as **{user['name']}**")
        sites = {site["id"]: site["name"] or site["url"] for site in user["jira_sites"]}
        site_ids = list(sites)
        default = link["site"] if link["site"] in sites else user["jira_site_id"]
        site_id = st.selectbox(
            "Jira site",
            site_ids,
            index=site_ids.index(default) if default in sites else 0,
            format_func=sites.get,
        )
        project = st.text_input("Project key", value=os.getenv("JIRA_PROJECT_KEY", "KAN"))
        if st.button("Sync stories from Jira", use_container_width=True):
            try:
                with st.spinner("Reading Jira..."):
                    result = api.sync(project.strip(), site_id)
                st.success(f"Synced {result['imported']} stories.")
            except ApiError as error:
                st.error(str(error))

        page = "Stories"
        if user["role"] == "admin":
            page = st.radio("Page", ["Stories", "Settings"])

    if page == "Settings":
        show_settings(api)
        st.stop()

    try:
        stories = {story["key"]: story for story in api.stories(site_id)}
    except ApiError as error:
        st.error(str(error))
        st.stop()
    if not stories:
        st.info("No stories yet. Use **Sync stories from Jira** in the sidebar.")
        st.stop()

    keys = list(stories)
    if link["story"] and link["story"] not in stories:
        st.warning(f"{link['story']} is not in your synced stories. Sync its project first.")
    chosen = st.selectbox(
        "User story",
        keys,
        index=keys.index(link["story"]) if link["story"] in stories else 0,
        format_func=lambda k: f"{k} - {stories[k]['title']}",
    )
    story = stories[chosen]
    show_story(story)
    st.divider()
    section = st.segmented_control(
        "Section",
        SECTIONS,
        default="Runs" if link["run"] else SECTIONS[0],
        label_visibility="collapsed",
    )
    if section == "Runs":
        linked = link["run"] if (link["site"], link["story"]) == (site_id, chosen) else None
        show_runs(api, story, site_id, user, linked)
    elif section == SECTIONS[2]:
        show_test_cases(story)
    else:
        show_model_b(api, story, site_id)


main()
