"""Run with python -m streamlit run frontend/app.py."""

import os

import streamlit as st

from backend.app import schemas
from frontend.account_views import account, destination_select
from frontend.api import (
    PAGE_SIZE, STRATEGIES, ApiClient, ApiError, api_url, demo_users, distance_text, filters, geo_params,
    option_labels, previous_offset, rating_text, require_uuid, search_text,
)

VIEWS = ("Explore", "POI Details", "Destination Details", "Nearby Places", "Semantic Search", "For You", "My Account")


@st.cache_data(ttl=120, max_entries=8, show_spinner=False)
def catalogue_options(base_url):
    api = ApiClient(base_url)
    return api.destinations(), api.categories()


def open_poi(identifier, source):
    st.session_state["selected_poi"] = identifier
    st.session_state["details_uuid"] = str(identifier)
    st.session_state["details_source"] = source
    st.session_state["navigation"] = "POI Details"


def navigation(view):
    st.session_state["navigation"] = view


def open_destination(identifier):
    st.session_state["selected_destination"] = identifier
    st.session_state["navigation"] = "Destination Details"


def open_review(kind, identifier):
    user = st.session_state.get("active_demo_user")
    st.session_state["review_target"] = kind
    st.session_state["account_section"] = "Reviews"
    if user:
        st.session_state[f"review:target:{user}"] = kind
        if kind == "destination":
            st.session_state[f"review:destination:{user}"] = identifier
        else:
            st.session_state[f"review:poi:{user}"] = str(identifier)
    if kind == "destination":
        st.session_state["selected_destination"] = identifier
    navigation("My Account")


def option(label, values, all_label, *, default=None):
    options = [None, *sorted(values, key=lambda identifier: values[identifier].casefold())]
    labels = option_labels(values)
    return st.selectbox(label, options, index=options.index(default) if default in options else 0,
                        format_func=lambda value: all_label if value is None else labels[value])


def filter_controls(destinations, categories, defaults=None):
    defaults = defaults or {}
    left, right = st.columns(2)
    with left:
        destination = option("Destination", destinations, "All destinations",
                             default=defaults.get("destination_id"))
    with right:
        category = option("Category", categories, "All categories", default=defaults.get("category_id"))
    return category, destination


def coordinates(defaults=None):
    defaults = defaults or {}
    latitude, longitude, distance = st.columns(3)
    with latitude:
        lat = st.number_input("Latitude", min_value=-90.0, max_value=90.0,
                              value=defaults.get("lat", 41.15), step=0.01, format="%.4f")
    with longitude:
        lon = st.number_input("Longitude", min_value=-180.0, max_value=180.0,
                              value=defaults.get("lon", -8.61), step=0.01, format="%.4f")
    with distance:
        radius = st.number_input("Radius (km)", min_value=0.1, max_value=500.0,
                                 value=defaults.get("radius_m", 5000) / 1000, step=0.5)
    return lat, lon, radius


def location_label(poi, destinations, categories):
    return f"{destinations.get(poi.destination_id, 'Destination unavailable')} · {categories.get(poi.category_id, 'Category unavailable')}"


def render_cards(items, destinations, categories, source):
    for i in range(0, len(items), 2):
        columns = st.columns(2)
        for column, poi in zip(columns, items[i:i + 2]):
            with column, st.container(border=True):
                st.subheader(poi.name)
                st.caption(location_label(poi, destinations, categories))
                summary = " ".join((poi.description or "").split())
                if summary:
                    st.text(summary if len(summary) <= 190 else summary[:187].rstrip() + "…")
                metrics = [rating_text(poi.rating_average, poi.rating_count)]
                if isinstance(poi, schemas.NearbyPoi):
                    metrics.append(distance_text(poi.distance_m) + " away")
                if isinstance(poi, (schemas.RankedPoi, schemas.Recommendation)) and poi.score is not None:
                    metrics.append(f"Similarity {poi.score:.3f}")
                st.caption(" · ".join(metrics))
                st.button("View details", key=f"{source}:{poi.id}", on_click=open_poi, args=(poi.id, source))


def update_offset(state_key, offset):
    st.session_state[state_key] = {**st.session_state[state_key], "offset": offset}


def render_page(api, path, item_type, state_key, destinations, categories, source, empty):
    state = st.session_state[state_key]
    offset = state["offset"]
    params = {**state, **filters(state.get("category_id"), state.get("destination_id")), "limit": PAGE_SIZE}
    params = {key: value for key, value in params.items() if value is not None}
    with st.spinner("Finding places…"):
        page = api.get(path, schemas.Page[item_type], params)
    if page.items:
        st.caption(f"Showing {offset + 1}–{offset + len(page.items)}")
        render_cards(page.items, destinations, categories, source)
    else:
        st.info(empty)
    previous, onward = st.columns(2)
    with previous:
        st.button("Previous page", key=f"{state_key}:prev", disabled=offset == 0,
                  on_click=update_offset, args=(state_key, previous_offset(offset)))
    with onward:
        st.button("Next page", key=f"{state_key}:next",
                  disabled=page.next_offset is None or page.next_offset <= offset,
                  on_click=update_offset, args=(state_key, page.next_offset))


def explore(api, destinations, categories):
    st.session_state.setdefault("explore_query", {"offset": 0})
    with st.form("explore_filters"):
        category, destination = filter_controls(destinations, categories, st.session_state["explore_query"])
        if st.form_submit_button("Apply filters", type="primary"):
            st.session_state["explore_query"] = {"category_id": category, "destination_id": destination, "offset": 0}
    selected = st.session_state["explore_query"].get("destination_id")
    if selected is not None:
        st.button("Open destination details", on_click=open_destination, args=(selected,))
    render_page(api, "/pois", schemas.Poi, "explore_query", destinations, categories, "Explore",
                "No places match these filters.")


def details(api, destinations, categories):
    source = st.session_state.get("details_source", "Explore")
    st.button(f"Back to {source}", on_click=navigation, args=(source,))
    with st.expander("Open a place by UUID"):
        with st.form("open_poi"):
            identifier = st.text_input("POI UUID", key="details_uuid", max_chars=64)
            if st.form_submit_button("Open place"):
                st.session_state["selected_poi"] = require_uuid(identifier)
    identifier = st.session_state.get("selected_poi")
    if identifier is None:
        st.info("Choose View details on a result card, or enter a POI UUID above.")
        return
    with st.spinner("Loading place details…"):
        detail = api.get(f"/pois/{identifier}", schemas.Detail[schemas.Poi])
    poi = detail.item
    st.header(poi.name)
    st.caption(location_label(poi, destinations, categories))
    with st.container(border=True):
        st.text(poi.description or "No description available.")
        st.write(rating_text(poi.rating_average, poi.rating_count))
        st.caption(f"Latitude {poi.lat:.5f} · Longitude {poi.lon:.5f}")
    user = st.session_state.get("active_demo_user")
    if user and st.button("Record this POI view"):
        api.request("POST", f"/users/{user}/activity/poi-views", schemas.PoiViewEvent, body={"poi_id": str(poi.id)})
        st.success("View added to your activity history.")
    st.button("Write a POI review", on_click=open_review, args=("poi", poi.id))
    recent_reviews(detail)


def destination_details(api, destinations, _categories):
    identifier = destination_select("Destination", destinations, "destination_details")
    if identifier is None:
        st.info("Select a destination to see its ratings and recent reviews.")
        return
    with st.spinner("Loading destination…"):
        detail = api.get(f"/destinations/{identifier}", schemas.Detail[schemas.Destination])
    item = detail.item
    st.header(item.name)
    st.caption(f"{item.region} · {item.country_code}")
    with st.container(border=True):
        st.text(item.description or "No description available.")
        st.write(rating_text(item.rating_average, item.rating_count))
        if item.lat is not None and item.lon is not None:
            st.caption(f"Latitude {item.lat:.5f} · Longitude {item.lon:.5f}")
    user = st.session_state.get("active_demo_user")
    if user and st.button("Save to destination favourites"):
        api.request("PUT", f"/users/{user}/favorites/destinations/{identifier}")
        st.success("Destination saved.")
    st.button("Write a destination review", on_click=open_review, args=("destination", identifier))
    recent_reviews(detail)


def recent_reviews(detail):
    st.subheader("Recent reviews")
    if detail.reviews_status == "unavailable":
        st.warning("Reviews are temporarily unavailable. The place details and rating summary are still available.")
    elif not detail.recent_reviews:
        st.info("There are no reviews for this place yet.")
    else:
        for review in detail.recent_reviews:
            with st.container(border=True):
                author = "Deleted user" if review.user_id is None else "Visitor"
                language = f" · {review.language.upper()}" if review.language else ""
                st.caption(f"{author} · {review.created_at:%d %b %Y}{language} · {review.rating} / 5")
                st.text(review.comment)


def nearby(api, destinations, categories):
    with st.form("nearby_filters"):
        defaults = st.session_state.get("nearby_query", {})
        lat, lon, radius = coordinates(defaults)
        category, destination = filter_controls(destinations, categories, defaults)
        if st.form_submit_button("Find nearby places", type="primary"):
            st.session_state["nearby_query"] = {**geo_params(lat, lon, radius), "category_id": category,
                                                "destination_id": destination, "offset": 0}
    if "nearby_query" not in st.session_state:
        st.info("Set a location and radius to find nearby places.")
        return
    render_page(api, "/search/nearby", schemas.NearbyPoi, "nearby_query", destinations, categories,
                "Nearby Places", "No places match this location, radius and filter selection.")


def semantic(api, destinations, categories):
    restrict_location = st.checkbox("Limit to a geographic radius", key="semantic_geo")
    with st.form("semantic_filters"):
        text = st.text_input("What would you like to find?", max_chars=500, key="semantic_text",
                             placeholder="Quiet museums in Porto / Praias tranquilas")
        category, destination = filter_controls(destinations, categories)
        if restrict_location:
            lat, lon, radius = coordinates()
        submitted = st.form_submit_button("Search", type="primary")
    if submitted:
        st.session_state.pop("semantic_result", None)
        params = {"q": search_text(text), "limit": PAGE_SIZE, **filters(category, destination)}
        if restrict_location:
            params.update(geo_params(lat, lon, radius))
        with st.spinner("Ranking places by similarity…"):
            items = api.get("/search/semantic", list[schemas.RankedPoi], params, timeout=120)
        st.session_state["semantic_result"] = (params["q"], items)
    result = st.session_state.get("semantic_result")
    if result is None:
        st.info("Search in Portuguese or English. You can combine your phrase with filters.")
    elif not result[1]:
        st.info("No places match this search. Try a broader phrase or fewer filters.")
    else:
        st.text(f"Results for: {result[0]}")
        render_cards(result[1], destinations, categories, "Semantic Search")


def clear_recommendations():
    st.session_state.pop("recommendations", None)


def for_you(api, destinations, categories):
    try:
        profiles = demo_users(os.getenv("TOURISM_DEMO_USERS"))
    except ApiError as error:
        st.warning(str(error))
        profiles = {}
    active_user = st.session_state.get("active_demo_user")
    if active_user is not None and active_user not in profiles.values():
        profiles = {f"Current demo profile · {str(active_user)[:8]}": active_user, **profiles}
    choices = [*profiles, ""]
    selected = st.selectbox("Demo profile", choices,
                            format_func=lambda value: value or "Enter a user UUID",
                            on_change=clear_recommendations, key="demo_profile")
    manual = st.text_input("Demo user UUID", max_chars=64, on_change=clear_recommendations,
                           key="demo_uuid") if not selected else None
    user = profiles.get(selected)
    if manual:
        try:
            user = require_uuid(manual)
        except ApiError:
            pass
    if st.button("Get recommendations", type="primary"):
        clear_recommendations()
        if user is None:
            raise ApiError("Enter a valid demo user UUID.")
        with st.spinner("Finding recommendations…"):
            result = api.get(f"/users/{user}/recommendations", schemas.Recommendations, {"limit": PAGE_SIZE})
        st.session_state["recommendations"] = (str(user), result)
    saved = st.session_state.get("recommendations")
    if saved is not None and saved[0] == str(user):
        result = saved[1]
        st.write(f"Strategy · {STRATEGIES[result.strategy]}")
        if result.degraded_sources:
            st.warning("Some sources are temporarily unavailable. These results use the available data.")
        if result.items:
            render_cards(result.items, destinations, categories, "For You")
        else:
            st.info("There are no recommendations for this profile yet.")
    else:
        st.info("Select a demo profile or enter a user UUID to see recommendations.")


def main():
    st.set_page_config(page_title="Smart Tourism", page_icon="📍", layout="wide")
    with st.sidebar:
        st.title("Smart Tourism")
        view = st.radio("Views", VIEWS, key="navigation", label_visibility="collapsed")
    st.title(view)
    try:
        base_url = api_url()
        with st.spinner("Loading catalogue filters…"):
            destinations, categories = catalogue_options(base_url)
        handlers = dict(zip(VIEWS, (explore, details, destination_details, nearby, semantic, for_you, account),
                            strict=True))
        handlers[view](ApiClient(base_url), destinations, categories)
    except ApiError as error:
        st.error(str(error))


if __name__ == "__main__":
    main()
