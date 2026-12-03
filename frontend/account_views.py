"""Editable demo account workflows that call FastAPI over HTTP."""

import streamlit as st

from backend.app import schemas
from frontend.api import PAGE_SIZE, option_labels, rating_text
from frontend.session import select_profile

SECTIONS = ("Profile", "Preferences", "Destination favourites", "Activity history", "Reviews")
RATING_MESSAGES = {
    "updated": ("success", "Review saved and the rating summary was refreshed."),
    "pending": ("warning", "Review saved. The rating refresh is queued."),
    "reconciliation_required": ("warning", "Review saved. The rating summary will need reconciliation."),
}


def apply_change(user, message, level="success"):
    st.session_state["account_banner"] = (user, level, message)
    st.rerun()


def profile_fields(prefix, profile=None):
    name = st.text_input("Display name", value=profile.display_name if profile else "", max_chars=100,
                         key=f"{prefix}:name")
    email = st.text_input("Email", value=profile.email if profile else "", max_chars=254, key=f"{prefix}:email")
    return {"display_name": name, "email": email}


def account_picker(api):
    page_size = 25
    offset = st.session_state.get("profile_picker_offset", 0)
    page = api.get("/users", schemas.Page[schemas.DemoUser], {"limit": page_size, "offset": offset})
    profiles = page.items
    choices = {"": "Choose a profile"}
    choices.update({str(row.id): f"{row.display_name} · {str(row.id)[:8]}" for row in profiles})
    with st.container(border=True):
        choice = st.selectbox("Demo profiles", list(choices), format_func=choices.get, key="account_picker")
        previous, onward, use = st.columns(3)
        if previous.button("Earlier profiles", disabled=offset == 0):
            st.session_state["profile_picker_offset"] = max(0, offset - page_size)
            st.rerun()
        if onward.button("More profiles", disabled=page.next_offset is None):
            st.session_state["profile_picker_offset"] = page.next_offset
            st.rerun()
        if use.button("Use demo profile", disabled=not choice, type="primary"):
            select_profile(next(profile for profile in profiles if str(profile.id) == choice))
            st.rerun()
        if not profiles:
            st.info("There are no demo profiles on this page.")
    with st.expander("Create a demo profile"):
        with st.form("create_profile", clear_on_submit=True):
            payload = profile_fields("create")
            if st.form_submit_button("Create profile", type="primary"):
                profile = api.request("POST", "/users", schemas.Profile, body=payload)
                select_profile(profile)
                apply_change(profile.id, "Demo profile created.")


def profile_editor(api, user, path):
    profile = api.get(path, schemas.Profile)
    with st.form(f"profile:{user}"):
        payload = profile_fields(f"profile:{user}", profile)
        if st.form_submit_button("Save profile", type="primary"):
            select_profile(api.request("PUT", path, schemas.Profile, body=payload))
            apply_change(user, "Profile updated.")


def preference_editor(api, user, path, categories):
    saved = api.get(f"{path}/preferences", schemas.Preferences)
    with st.form(f"preferences:{user}"):
        selection = st.multiselect("Preferred categories", sorted(categories, key=categories.get),
                                   default=[key for key in saved.category_ids if key in categories],
                                   format_func=categories.get)
        if st.form_submit_button("Save preferences", type="primary"):
            api.request("PUT", f"{path}/preferences", schemas.Preferences, body={"category_ids": selection})
            apply_change(user, "Preferences updated.")


def offset(section):
    return st.session_state.setdefault("account_offsets", {}).get(section, 0)


def set_offset(section, value):
    st.session_state.setdefault("account_offsets", {})[section] = value


def paging(section, next_offset):
    current = offset(section)
    left, right = st.columns(2)
    with left:
        st.button("Previous page", key=f"{section}:previous", disabled=current == 0,
                  on_click=set_offset, args=(section, max(0, current - PAGE_SIZE)))
    with right:
        st.button("Next page", key=f"{section}:next", disabled=next_offset is None,
                  on_click=set_offset, args=(section, next_offset))


def destination_select(label, destinations, key):
    options = sorted(destinations, key=destinations.get)
    default = st.session_state.get("selected_destination")
    return st.selectbox(label, options, index=options.index(default) if default in options else None,
                        format_func=option_labels(destinations).get, key=key)


def poi_select(api, destinations, key):
    destination = destination_select("Destination", destinations, f"{key}:destination")
    if destination is None:
        return None
    places = {place.id: place for place in api.places(destination)}
    names = {identifier: place.name for identifier, place in places.items()}
    options = sorted(names, key=lambda identifier: names[identifier].casefold())
    selected = st.session_state.get("selected_poi")
    identifier = st.selectbox("Place", options, index=options.index(selected) if selected in options else None,
                              format_func=option_labels(names).get, key=f"{key}:poi:{destination}")
    return places.get(identifier)


def destinations_editor(api, user, path, destinations):
    base = f"{path}/favorites/destinations"
    with st.form(f"favorite:{user}"):
        choice = destination_select("Destination to save", destinations, f"favorite:choice:{user}")
        if st.form_submit_button("Save destination", type="primary", disabled=not destinations):
            if choice is None:
                st.warning("Choose a destination first.")
            else:
                api.request("PUT", f"{base}/{choice}")
                set_offset("favorites", 0)
                apply_change(user, "Destination saved.")
    page = api.get(base, schemas.Page[schemas.FavoriteDestination], {"limit": PAGE_SIZE, "offset": offset("favorites")})
    if not page.items:
        st.info("There are no saved destinations on this page.")
    for destination in page.items:
        with st.container(border=True):
            st.subheader(destination.name)
            st.caption(f"{destination.region} · Saved {destination.saved_at:%d %b %Y}")
            if st.button("Remove from favourites", key=f"favorite:remove:{destination.id}"):
                api.request("DELETE", f"{base}/{destination.id}")
                set_offset("favorites", 0)
                apply_change(user, "Destination removed from favourites.")
    paging("favorites", page.next_offset)


def activity_history(api, user, path):
    page = api.get(f"{path}/activity", schemas.Page[schemas.ActivityEvent],
                   {"limit": PAGE_SIZE, "offset": offset("activity")})
    if not page.items:
        st.info("There is no activity on this page. Open a POI and record a view to start your history.")
    for event in page.items:
        with st.container(border=True):
            st.caption(f"{event.created_at:%d %b %Y · %H:%M} UTC")
            if isinstance(event, schemas.PoiViewEvent):
                st.text(f"POI view · {event.poi_id}")
            else:
                st.text(f"Semantic search · {event.details.query_text}")
    paging("activity", page.next_offset)


def review_fields(prefix, review=None):
    rating = st.slider("Rating", 1, 5, review.rating if review else 5, key=f"{prefix}:rating")
    comment = st.text_area("Review", value=review.comment if review else "", max_chars=3000, key=f"{prefix}:comment")
    language = st.text_input("Language code (optional)", value=(review.language or "") if review else "",
                             max_chars=16, placeholder="pt or en", key=f"{prefix}:language")
    return {"rating": rating, "comment": comment, "language": language.strip() or None}


def show_rating_result(user, result, *, deleted=False):
    level, message = RATING_MESSAGES[result.rating_refresh]
    apply_change(user, message.replace("Review saved", "Review deleted") if deleted else message, level)


def review_editor(api, user, path, destinations):
    base = f"{path}/reviews"
    default_target = st.session_state.get("review_target", "poi")
    kind = st.radio("Review target", ("poi", "destination"), index=0 if default_target == "poi" else 1,
                    format_func=lambda value: "Point of interest" if value == "poi" else "Destination",
                    horizontal=True, key=f"review:target:{user}")
    if kind == "destination":
        identifier = destination_select("Destination", destinations, f"review:destination:{user}")
        place = api.get(f"/destinations/{identifier}", schemas.Detail[schemas.Destination]).item if identifier else None
    else:
        place = poi_select(api, destinations, f"review:place:{user}")
    if place:
        st.caption(f"{place.name} · {rating_text(place.rating_average, place.rating_count)}")
    with st.form(f"review:create:{user}"):
        payload = review_fields(f"review:create:{user}")
        if st.form_submit_button("Publish review", type="primary", disabled=place is None):
            result = api.request("POST", base, schemas.ReviewMutation,
                                 body={**payload, "target_type": kind, "target_id": str(place.id)})
            set_offset("reviews", 0)
            show_rating_result(user, result)

    page = api.get(base, schemas.Page[schemas.ManagedReview], {"limit": PAGE_SIZE, "offset": offset("reviews")})
    st.subheader("Your reviews")
    if not page.items:
        st.info("There are no reviews on this page.")
    for review in page.items:
        target = (destinations.get(review.target_id, "Destination unavailable") if review.target_type == "destination"
                  else f"POI · {review.target_id}")
        with st.container(border=True):
            st.caption(f"{target} · {review.rating} / 5 · {review.created_at:%d %b %Y}")
            st.text(review.comment)
            with st.expander("Edit or delete review"):
                with st.form(f"edit:{review.id}"):
                    changes = review_fields(f"edit:{review.id}", review)
                    if st.form_submit_button("Save changes"):
                        result = api.request("PUT", f"{base}/{review.id}", schemas.ReviewMutation, body=changes)
                        show_rating_result(user, result)
                confirm = st.checkbox("Confirm deletion", key=f"confirm:{review.id}")
                if st.button("Delete review", key=f"delete:{review.id}", disabled=not confirm):
                    result = api.request("DELETE", f"{base}/{review.id}", schemas.ReviewDeletion)
                    set_offset("reviews", 0)
                    show_rating_result(user, result, deleted=True)
    paging("reviews", page.next_offset)


def account(api, destinations, categories):
    st.caption("Local demo profiles let you choose an identity in this session. They do not authenticate the user.")
    account_picker(api)
    user = st.session_state.get("active_demo_user")
    if user is None:
        st.info("Select or create a demo profile to manage its preferences, saved destinations, activity and reviews.")
        return
    path = f"/users/{user}"
    banner = st.session_state.pop("account_banner", None)
    if banner is not None and banner[0] == user:
        getattr(st, banner[1])(banner[2])
    section = st.radio("Account section", SECTIONS, horizontal=True, key="account_section")
    with st.spinner("Loading demo account…"):
        if section == "Profile":
            profile_editor(api, user, path)
        elif section == "Preferences":
            preference_editor(api, user, path, categories)
        elif section == "Destination favourites":
            destinations_editor(api, user, path, destinations)
        elif section == "Activity history":
            activity_history(api, user, path)
        else:
            review_editor(api, user, path, destinations)
