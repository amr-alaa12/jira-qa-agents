"""Pipeline settings, for administrators."""

from __future__ import annotations

import streamlit as st

from frontend.api_client import ApiClient, ApiError


def show_settings(api: ApiClient) -> None:
    st.subheader("Pipeline settings")
    if st.session_state.pop("settings-saved", False):
        st.success("Settings saved. Runs in progress keep the old ones.")
    try:
        config = api.config()
    except ApiError as error:
        st.error(str(error))
        return
    rules = config["heal_rules"]

    with st.form("settings"):
        left, right = st.columns(2)
        threshold = left.number_input("Lowest accepted score", 0.0, 1.0, config["threshold"], 0.05)
        pass_runs = right.number_input("Test runs that must pass", 1, None, config["pass_runs"])
        max_reruns = left.number_input(
            "Re-runs after an environment error", 1, None, config["max_reruns"]
        )
        default = right.number_input(
            "Heals for a story without story points", 1, None, config["max_heals_default"]
        )

        st.markdown("#### Heals by story size")
        st.caption("Smallest stories first. A story uses the first row that is large enough.")
        steps = st.data_editor(
            rules["by_points"],
            num_rows="dynamic",
            hide_index=True,
            column_config={
                "max_points": st.column_config.NumberColumn("Up to story points", required=True),
                "heals": st.column_config.NumberColumn("Heals", step=1, required=True),
            },
            key="heal-steps",
        )
        large = st.number_input("Heals for larger stories", 1, None, rules["large_stories"])

        st.markdown("#### Highest number of heals by priority")
        st.caption("Priorities that are not listed have no limit of their own.")
        caps = st.data_editor(
            rules["priority_caps"],
            num_rows="dynamic",
            hide_index=True,
            column_config={
                "priority": st.column_config.TextColumn("Jira priority", required=True),
                "heals": st.column_config.NumberColumn("Heals", step=1, required=True),
            },
            key="heal-caps",
        )
        if not st.form_submit_button("Save settings", type="primary"):
            return
    try:
        api.update_config(
            {
                "threshold": threshold,
                "pass_runs": pass_runs,
                "max_reruns": max_reruns,
                "max_heals_default": default,
                "heal_rules": {
                    "by_points": steps,
                    "large_stories": large,
                    "priority_caps": caps,
                },
            }
        )
    except ApiError as error:
        st.error(str(error))
    else:
        st.session_state["settings-saved"] = True
        st.rerun()
