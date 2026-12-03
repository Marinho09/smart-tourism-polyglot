"""Demo identity state and refresh-safe links."""

import streamlit as st

from backend.app import schemas
from frontend.api import ApiError, require_uuid


def select_profile(profile):
    user = profile.id if profile else None
    if user != st.session_state.get("active_demo_user"):
        st.session_state["account_offsets"] = {}
        for key in ("recommendations", "account_banner"):
            st.session_state.pop(key, None)
    if profile:
        st.session_state["active_demo_user"] = user
        st.session_state["active_demo_name"] = profile.display_name
        st.query_params["demo"] = str(user)
    else:
        st.session_state.pop("active_demo_user", None)
        st.session_state.pop("active_demo_name", None)
        if "demo" in st.query_params:
            del st.query_params["demo"]


def restore_profile(api):
    if st.session_state.pop("clear_demo_selection", False):
        select_profile(None)
        return
    raw = st.query_params.get("demo")
    if raw is None:
        return
    if raw == str(st.session_state.get("active_demo_user")) and "active_demo_name" in st.session_state:
        return
    try:
        user = require_uuid(raw)
    except ApiError:
        select_profile(None)
        st.warning("This demo profile link is invalid. Choose a profile in My Account.")
        return
    try:
        profile = api.get(f"/users/{user}", schemas.Profile)
    except ApiError as error:
        if error.status_code != 404:
            raise
        select_profile(None)
        st.warning("This demo profile is no longer available. Choose another in My Account.")
    else:
        select_profile(profile)


def clear_profile():
    st.session_state["clear_demo_selection"] = True
