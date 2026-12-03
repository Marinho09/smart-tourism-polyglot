"""Run with python -m streamlit run frontend/app.py."""

from math import log2
from os import getenv

import streamlit as st
import pydeck as pdk

from backend.app import schemas
from frontend.account_views import account, destination_select, destinations_editor, poi_select
from frontend.api import (
    PAGE_SIZE, STRATEGIES, ApiClient, ApiError, api_url, distance_text, filters, geo_params,
    option_labels, previous_offset, rating_text, search_text,
)
from frontend.session import clear_profile, restore_profile
from frontend.presentation import (
    ASSETS, category_photo, city_photo, destination_card, destination_hero, destination_overview,
    destination_review_cards, hero, photograph,
)

VIEW_LABELS = {
    "Explore": "Discover",
    "Nearby Places": "Explore Map",
    "Semantic Search": "Search",
    "For You": "For You",
    "Saved Destinations": "Saved Places",
    "My Account": "Profile",
    "Destination Details": "Destinations",
    "POI Details": "Place Details",
}


@st.cache_data(ttl=120, max_entries=8, show_spinner=False)
def catalogue_options(base_url):
    api = ApiClient(base_url)
    return list(api.destination_rows()), api.categories()


def open_poi(identifier, source):
    st.session_state["selected_poi"] = identifier
    st.session_state["details_source"] = source
    navigation("POI Details")


def navigation(view):
    if view in ("POI Details", "Destination Details"):
        st.session_state["detail_view"] = view
    else:
        exit_details()
        st.session_state["navigation"] = view


def exit_details():
    st.session_state.pop("detail_view", None)


def switch_profile():
    st.session_state["expand_picker"] = True
    navigation("My Account")


def open_destination(identifier):
    st.session_state["destination_source"] = st.session_state.get(
        "detail_view", st.session_state.get("navigation", "Explore")
    )
    st.session_state["selected_destination"] = identifier
    navigation("Destination Details")


def open_review(kind, identifier, destination=None):
    user = st.session_state.get("active_demo_user")
    st.session_state["review_target"] = kind
    st.session_state["account_section"] = "Reviews"
    if user:
        st.session_state[f"review:target:{user}"] = kind
        if kind == "destination":
            st.session_state[f"review:destination:{user}"] = identifier
        else:
            st.session_state["selected_poi"] = identifier
            st.session_state[f"review:place:{user}:destination"] = destination
            st.session_state[f"review:place:{user}:poi:{destination}"] = identifier
            st.session_state["selected_destination"] = destination
    if kind == "destination":
        st.session_state["selected_destination"] = identifier
    navigation("My Account")


def option(label, values, all_label, *, default=None, key=None):
    options = [None, *sorted(values, key=lambda identifier: values[identifier].casefold())]
    labels = option_labels(values)
    return st.selectbox(label, options, index=options.index(default) if default in options else 0,
                        format_func=lambda value: all_label if value is None else labels[value], key=key)


def filter_controls(destinations, categories, defaults=None):
    defaults = defaults or {}
    left, right = st.columns(2)
    with left:
        destination = option("Destination", destinations, "All destinations",
                             default=defaults.get("destination_id"))
    with right:
        category = option("Category", categories, "All categories", default=defaults.get("category_id"))
    return category, destination


def coordinate_inputs(defaults, *, key_prefix=None):
    defaults = defaults or {}
    latitude, longitude = st.columns(2)
    with latitude:
        lat = st.number_input("Latitude", min_value=-90.0, max_value=90.0,
                              value=defaults.get("lat", 41.15), step=0.01, format="%.4f",
                              key=f"{key_prefix}:lat" if key_prefix else None)
    with longitude:
        lon = st.number_input("Longitude", min_value=-180.0, max_value=180.0,
                              value=defaults.get("lon", -8.61), step=0.01, format="%.4f",
                              key=f"{key_prefix}:lon" if key_prefix else None)
    return lat, lon


def radius_input(default, *, key=None):
    return st.number_input("Radius (km)", min_value=0.1, max_value=500.0, value=default, step=0.5, key=key)


def coordinates(defaults):
    lat, lon = coordinate_inputs(defaults)
    return lat, lon, radius_input(defaults.get("radius_m", 5000) / 1000)


def location_label(poi, destinations, categories):
    return f"{destinations.get(poi.destination_id, 'Destination unavailable')} · {categories.get(poi.category_id, 'Category unavailable')}"


def render_cards(items, destinations, categories, source, *, columns_count=3, map_actions=False):
    for i in range(0, len(items), columns_count):
        columns = [st.container()] if columns_count == 1 else st.columns(columns_count)
        for column, poi in zip(columns, items[i:i + columns_count]):
            with column, st.container(border=True):
                category = categories.get(poi.category_id, "Place")
                if not map_actions:
                    photograph(category_photo(category, poi.id, destinations.get(poi.destination_id)), category)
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
                if map_actions:
                    st.button("Focus on map", key=f"focus:{poi.id}", on_click=focus_marker, args=(poi.id,))


def update_offset(state_key, offset):
    st.session_state[state_key] = {**st.session_state[state_key], "offset": offset}
    if state_key == "nearby_query":
        focus_marker(None)


def render_page(api, path, item_type, state_key, destinations, categories, source, empty, *, map_panel=None):
    state = st.session_state[state_key]
    offset = state["offset"]
    params = {**state, **filters(state.get("category_id"), state.get("destination_id")), "limit": PAGE_SIZE}
    params = {key: value for key, value in params.items() if value is not None}
    with st.spinner("Finding places…"):
        page = api.get(path, schemas.Page[item_type], params)
    if page.items:
        st.caption(f"Showing {offset + 1}–{offset + len(page.items)}")
        if map_panel is not None:
            with map_panel:
                nearby_map(page.items, state)
        render_cards(page.items, destinations, categories, source, columns_count=1 if map_panel else 3,
                     map_actions=map_panel is not None)
    else:
        st.info(empty)
        if map_panel is not None:
            with map_panel:
                st.info("There are no pins on this page. Try changing or resetting the filters.")
    previous, onward = st.columns(2)
    with previous:
        st.button("Previous page", key=f"{state_key}:prev", disabled=offset == 0,
                  on_click=update_offset, args=(state_key, previous_offset(offset)))
    with onward:
        st.button("Next page", key=f"{state_key}:next",
                  disabled=page.next_offset is None or page.next_offset <= offset,
                  on_click=update_offset, args=(state_key, page.next_offset))


def set_discover_category(category):
    st.session_state["explore_query"] = {**st.session_state["explore_query"], "category_id": category, "offset": 0}


def browse_destination_places(destination):
    st.session_state["explore_query"] = {"destination_id": destination, "offset": 0}
    navigation("Explore")


def explore(api, destinations, categories, destination_rows):
    hero()
    with st.container(key="hero_search"):
        with st.form("discover_search", border=False):
            query = st.text_input("Where would you like to explore?", max_chars=500, placeholder="Quiet beaches for families")
            if st.form_submit_button("Search places", type="primary"):
                st.session_state["semantic_query"] = {"q": search_text(query)}
                st.session_state["run_discover_search"] = True
                st.session_state.pop("semantic_text", None)
                st.session_state["pending_navigation"] = "Semantic Search"
                st.rerun()
    featured = [row for row in destination_rows if city_photo(row.name)]
    if featured:
        st.header("Featured destinations")
        for column, item in zip(st.columns(len(featured[:3])), featured[:3]):
            with column, st.container(border=True):
                destination_card(item.name, item.region, item.rating_average, item.rating_count)
                st.button("Explore destination", key=f"featured:{item.id}", on_click=open_destination, args=(item.id,))
    if destinations:
        with st.expander("Browse all destinations"):
            target = destination_select("Browse destination", destinations, "discover_destination")
            st.button("Open destination", disabled=target is None, on_click=open_destination, args=(target,))
    st.session_state.setdefault("explore_query", {"offset": 0})
    st.header("Places to explore")
    labels = {"Praia": "Beaches", "Museu": "Museums", "Parque": "Nature", "Restaurante": "Restaurants",
              "Monumento": "Monuments", "Miradouro": "Viewpoints"}
    chips = list(categories.items())[:6]
    for start in range(0, len(chips), 3):
        for column, (identifier, name) in zip(st.columns(3), chips[start:start + 3]):
            with column:
                st.button(labels.get(name, name), key=f"category:{identifier}", on_click=set_discover_category,
                          args=(identifier,), type="primary" if st.session_state["explore_query"].get(
                              "category_id") == identifier else "secondary")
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
    if source != "POI Details":
        st.button(f"Back to {VIEW_LABELS[source]}", on_click=navigation, args=(source,))
    with st.expander("Find a place by name"):
        place = poi_select(api, destinations, "browse_place")
        if place and st.button("Open place"):
            st.session_state["selected_poi"] = place.id
            st.session_state["selected_destination"] = place.destination_id
    identifier = st.session_state.get("selected_poi")
    if identifier is None:
        st.info("Choose a place by name above, or open a card in Discover.")
        return
    with st.spinner("Loading place details…"):
        detail = api.get(f"/pois/{identifier}", schemas.Detail[schemas.Poi])
    poi = detail.item
    st.header(poi.name)
    st.caption(location_label(poi, destinations, categories))
    category = categories.get(poi.category_id, "Place")
    photograph(category_photo(category, poi.id, destinations.get(poi.destination_id)), category, wide=True)
    with st.container(border=True):
        st.text(poi.description or "No description available.")
        st.write(rating_text(poi.rating_average, poi.rating_count))
        st.caption(f"Latitude {poi.lat:.5f} · Longitude {poi.lon:.5f}")
    user = st.session_state.get("active_demo_user")
    if user and st.button("Record this POI view"):
        api.request("POST", f"/users/{user}/activity/poi-views", schemas.PoiViewEvent, body={"poi_id": str(poi.id)})
        st.success("View added to your activity history.")
    st.button("Write a POI review", on_click=open_review, args=("poi", poi.id, poi.destination_id))
    st.button("Explore nearby places", on_click=open_nearby, args=(poi.lat, poi.lon))
    st.button("View destination", on_click=open_destination, args=(poi.destination_id,))
    if st.toggle("Show location on a map", key=f"poi_location:{poi.id}"):
        st.map(map_points([poi]), latitude="lat", longitude="lon", color="#173F38", zoom=13)
    recent_reviews(detail)


def destination_details(api, destinations, _categories):
    source = st.session_state.get("destination_source", "Explore")
    back, picker = st.columns([1, 2], vertical_alignment="bottom")
    with back:
        if source != "Destination Details":
            st.button(f"Back to {VIEW_LABELS[source]}", icon=":material/arrow_back:", on_click=navigation, args=(source,))
    with picker:
        identifier = destination_select("Destination", destinations, "destination_details")
    if identifier is None:
        st.info("Select a destination to see its ratings and recent reviews.")
        return
    with st.spinner("Loading destination…"):
        detail = api.get(f"/destinations/{identifier}", schemas.Detail[schemas.Destination])
    item = detail.item
    destination_hero(item)
    destination_overview(item)
    user = st.session_state.get("active_demo_user")
    with st.container(key="destination_actions"):
        st.header("Plan your visit")
        places, city_map = st.columns(2)
        with places:
            st.button("Browse places in this destination", type="primary", width="stretch", icon=":material/explore:",
                      on_click=browse_destination_places, args=(identifier,))
        with city_map:
            st.button("Explore this city on the map", width="stretch", icon=":material/map:",
                      on_click=open_city_map, args=(item.id,))
        save, write = st.columns(2)
        with save:
            if user:
                destination_save_button(api, user, identifier)
            else:
                st.button("Choose a profile to save this destination", width="stretch", icon=":material/bookmark:",
                          on_click=navigation, args=("My Account",))
        with write:
            st.button("Write a destination review", width="stretch", icon=":material/edit:",
                      on_click=open_review, args=("destination", identifier))
    if item.lat is not None and item.lon is not None:
        with st.container(key="destination_map_preview"):
            if st.toggle("Show location on a map", key=f"destination_location:{item.id}"):
                st.map(map_points([item]), latitude="lat", longitude="lon", color="#173F38", zoom=12)
    with st.container(key="destination_reviews"):
        st.header("Recent reviews")
        if detail.reviews_status == "unavailable":
            st.warning("Reviews are temporarily unavailable. The destination rating is still available.")
        elif not detail.recent_reviews:
            st.info("There are no reviews for this destination yet.")
        else:
            authors = {}
            for user_id in dict.fromkeys(review.user_id for review in detail.recent_reviews if review.user_id):
                try:
                    authors[user_id] = api.get(f"/users/{user_id}", schemas.DemoUser).display_name
                except ApiError:
                    continue
            destination_review_cards(detail.recent_reviews, authors)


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


def destination_save_button(api, user, identifier):
    base = f"/users/{user}/favorites/destinations"
    offset = 0
    while True:
        page = api.get(base, schemas.Page[schemas.FavoriteDestination], {"limit": 100, "offset": offset})
        saved = any(row.id == identifier for row in page.items)
        if saved or page.next_offset is None:
            break
        if page.next_offset <= offset:
            raise ApiError("The API returned invalid saved destination pagination.")
        offset = page.next_offset
    if st.button("Remove saved destination" if saved else "Save destination", width="stretch",
                 icon=":material/bookmark_added:" if saved else ":material/bookmark:"):
        api.request("DELETE" if saved else "PUT", f"{base}/{identifier}")
        st.toast("Destination removed." if saved else "Destination saved.")
        st.rerun()


def map_points(items):
    return [{"lat": item.lat, "lon": item.lon} for item in items]


def focus_marker(identifier):
    st.session_state["nearby_focus"] = identifier


def open_nearby(lat, lon):
    reset_map_filters()
    st.session_state["nearby_filters"] = {"centre": "Custom location", "lat": lat, "lon": lon, "radius": 5.0}
    navigation("Nearby Places")


def open_city_map(city):
    reset_map_filters()
    st.session_state["nearby_filters"] = {"city": city}
    navigation("Nearby Places")


def reset_map_filters():
    for key in ("nearby_query", "nearby_filters", "nearby_focus"):
        st.session_state.pop(key, None)
    st.session_state["nearby_filter_revision"] = st.session_state.get("nearby_filter_revision", 0) + 1


def map_query(destination, category, centre=None, radius=5):
    return {**filters(category, destination), **(geo_params(*centre, radius) if centre else {})}


def map_view(items, state, focus=None):
    if focus is not None:
        return pdk.ViewState(latitude=focus.lat, longitude=focus.lon, zoom=14)
    if "lat" in state:
        return pdk.ViewState(latitude=state["lat"], longitude=state["lon"],
                             zoom=max(4, min(15, 15 - log2(state["radius_m"] / 500))))
    south, north = min(item.lat for item in items), max(item.lat for item in items)
    west, east = min(item.lon for item in items), max(item.lon for item in items)
    span = max(north - south, east - west, 0.02)
    return pdk.ViewState(latitude=(south + north) / 2, longitude=(west + east) / 2,
                         zoom=max(1, min(13, log2(160 / span))))


def nearby_map(items, state):
    focus = next((item for item in items if item.id == st.session_state.get("nearby_focus")), None)
    data = [
        {**point, "id": str(item.id), "name": item.name,
         "tooltip": f"{item.name}\n{distance_text(item.distance_m)} from search centre"
         if isinstance(item, schemas.NearbyPoi) else item.name,
         "color": [230, 166, 108] if item == focus else [23, 63, 56]}
        for item, point in zip(items, map_points(items), strict=True)
    ]
    layer = pdk.Layer("ScatterplotLayer", data, id="places", pickable=True, get_position="[lon, lat]",
                      get_fill_color="color", get_radius=10, radius_units="pixels",
                      stroked=True, get_line_color=[255, 255, 255], line_width_min_pixels=2)
    deck = pdk.Deck(layers=[layer], initial_view_state=map_view(items, state, focus), map_provider="carto",
                    map_style="light", tooltip={"text": "{tooltip}"})
    event = st.pydeck_chart(deck, height=610, key=f"nearby-map:{state}:{focus.id if focus else ''}",
                           on_select="rerun", selection_mode="single-object")
    selected = event.selection.objects.get("places", [])
    marker = next((item for item in items if selected and str(item.id) == selected[0].get("id")), None)
    if marker:
        st.caption(marker.name)
        st.button("Open selected place", on_click=open_poi, args=(marker.id, "Nearby Places"))


def nearby(api, destinations, categories, destination_rows):
    defaults = st.session_state.get("nearby_filters", {})
    revision = st.session_state.get("nearby_filter_revision", 0)
    widget_prefix = f"map-{revision}" if revision else "map"
    cities = {item.id: item for item in destination_rows}
    with st.container(key="map_layout"):
        large, results = st.columns([3, 2], vertical_alignment="top")
        with large:
            map_panel = st.container(key="map_canvas")
    with results:
        with st.container(border=True):
            st.subheader("Find places by city")
            city = option("City or destination", destinations, "All destinations", default=defaults.get("city"),
                          key=f"{widget_prefix}:city")
            category = option("Category", categories, "All categories", default=defaults.get("category"),
                              key=f"{widget_prefix}:category")
            st.button("Reset filters", on_click=reset_map_filters)
            modes = ("Browse destinations", "Around city centre", "Custom location")
            mode = st.selectbox("Search area", modes, index=modes.index(defaults.get("centre", modes[0])),
                                key=f"{widget_prefix}:centre")
            centre = None
            radius = defaults.get("radius", 5.0)
            coords = {key: defaults[key] for key in ("lat", "lon") if key in defaults}
            if mode == modes[1]:
                row = cities.get(city)
                if row and row.lat is not None and row.lon is not None:
                    centre = (row.lat, row.lon)
                else:
                    st.caption("Choose a destination with a mapped centre to search by radius.")
            elif mode == modes[2]:
                centre = coordinate_inputs(coords, key_prefix=widget_prefix)
                coords = dict(zip(("lat", "lon"), centre, strict=True))
            if centre:
                radius = radius_input(radius, key=f"{widget_prefix}:radius")
            st.session_state["nearby_filters"] = {"city": city, "category": category, "centre": mode,
                                                 "radius": radius, **coords}
        query = map_query(city, category, centre, radius)
        previous = st.session_state.get("nearby_query", {})
        if query != {key: value for key, value in previous.items() if key != "offset"}:
            focus_marker(None)
            previous = {}
        st.session_state["nearby_query"] = {**query, "offset": previous.get("offset", 0)}
        path, item_type = ("/search/nearby", schemas.NearbyPoi) if centre else ("/pois", schemas.Poi)
        render_page(api, path, item_type, "nearby_query", destinations, categories, "Nearby Places",
                    "No places match these filters.", map_panel=map_panel)


def semantic(api, destinations, categories):
    defaults = st.session_state.get("semantic_query", {})
    st.write("Describe the place or experience you have in mind, in English or Portuguese.")
    examples = ("Quiet beaches for families", "Traditional restaurants in Porto",
                "Museums and cultural attractions", "Peaceful places surrounded by nature")
    with st.expander("Search ideas"):
        for index, example in enumerate(examples):
            if st.button(example, key=f"semantic_example:{index}"):
                st.session_state["semantic_text"] = example
    restrict_location = st.checkbox("Limit to a geographic radius", value="lat" in defaults, key="semantic_geo")
    with st.form("semantic_filters"):
        text = st.text_input("What would you like to find?", value=defaults.get("q", ""), max_chars=500, key="semantic_text",
                             placeholder="Quiet museums in Porto / Praias tranquilas")
        category, destination = filter_controls(destinations, categories, defaults)
        if restrict_location:
            lat, lon, radius = coordinates(defaults)
        submitted = st.form_submit_button("Search", type="primary")
    if st.session_state.pop("run_discover_search", False):
        submitted = True
    if submitted:
        st.session_state.pop("semantic_result", None)
        params = {"q": search_text(text), "limit": PAGE_SIZE, **filters(category, destination)}
        if restrict_location:
            params.update(geo_params(lat, lon, radius))
        st.session_state["semantic_query"] = {**params, "destination_id": destination}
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
    user = st.session_state.get("active_demo_user")
    if user is None:
        st.info("Make this trip yours. Choose a demo profile to discover places inspired by your interests.")
        st.button("Choose a profile", on_click=navigation, args=("My Account",))
        return
    st.header("Places picked for you.")
    st.write("Discover destinations inspired by your interests and travel activity.")
    prefs = api.get(f"/users/{user}/preferences", schemas.Preferences)
    preferred = [categories[key] for key in prefs.category_ids if key in categories]
    if preferred:
        st.caption("Your interests · " + " · ".join(preferred))
    if st.button("Get recommendations", type="primary"):
        clear_recommendations()
        with st.spinner("Finding recommendations…"):
            result = api.get(f"/users/{user}/recommendations", schemas.Recommendations, {"limit": PAGE_SIZE})
        st.session_state["recommendations"] = (str(user), result)
    saved = st.session_state.get("recommendations")
    if saved is not None and saved[0] == str(user):
        result = saved[1]
        st.write(f"Strategy · {STRATEGIES[result.strategy]}")
        explanation = {
            "personalized": "Inspired by your recent activity and interests.",
            "preferences": "Based on the categories you prefer.",
            "popular": "Popular places to get you started while we learn what you enjoy.",
        }
        st.caption(explanation[result.strategy])
        if result.degraded_sources:
            st.warning("Some sources are temporarily unavailable. These results use the available data.")
        if result.items:
            render_cards(result.items, destinations, categories, "For You")
        else:
            st.info("There are no recommendations for this profile yet.")
    else:
        st.info("Discover places based on your saved preferences and activity.")


def saved_destinations(api, destinations, _categories):
    user = st.session_state.get("active_demo_user")
    if user is None:
        st.info("Choose a demo profile to save destinations for later.")
        st.button("Choose a profile", on_click=navigation, args=("My Account",))
        return
    banner = st.session_state.pop("account_banner", None)
    if banner and banner[0] == user:
        getattr(st, banner[1])(banner[2])
    destinations_editor(api, user, f"/users/{user}", destinations, open_details=open_destination)


def main():
    st.set_page_config(page_title="Smart Tourism", page_icon="📍", layout="wide")
    try:
        base_url = api_url()
        api = ApiClient(base_url)
        restore_profile(api)
        st.html(ASSETS / "theme.css")
        requested = st.session_state.pop("pending_navigation", None)
        if requested:
            navigation(requested)
        with st.container(key="travel_nav"):
            brand, identity = st.columns([3, 2])
            with brand:
                st.html('<div class="travel-wordmark">Smart Tourism</div>')
                if getenv("TOURISM_EDITORIAL_DEMO") == "1":
                    st.caption("Demonstration catalog with synthetically generated places and reviews.")
            with identity:
                active_name = st.session_state.get("active_demo_name")
                st.text(active_name or "Browsing as a guest")
                if active_name:
                    with st.popover("Demo profile"):
                        st.button("Switch profile", on_click=switch_profile)
                        st.button("Clear selection", on_click=clear_profile)
            sections = list(VIEW_LABELS)[:6]
            selected = st.radio("Views", sections, key="navigation", format_func=VIEW_LABELS.get,
                                horizontal=True, label_visibility="collapsed", on_change=exit_details)
        view = st.session_state.get("detail_view", selected)
        if view not in ("Explore", "Destination Details"):
            st.title(VIEW_LABELS[view])
        with st.spinner("Loading catalogue filters…"):
            destination_rows, categories = catalogue_options(base_url)
            destinations = {item.id: item.name for item in destination_rows}
        handlers = {
            "Explore": lambda client, places, types: explore(client, places, types, destination_rows),
            "POI Details": details,
            "Destination Details": destination_details,
            "Nearby Places": lambda client, places, types: nearby(client, places, types, destination_rows),
            "Semantic Search": semantic,
            "For You": for_you,
            "My Account": account,
            "Saved Destinations": saved_destinations,
        }
        handlers[view](api, destinations, categories)
        with st.popover("Photo credits"):
            st.markdown((ASSETS / "README.md").read_text(encoding="utf-8"))
    except ApiError as error:
        st.error(str(error))


if __name__ == "__main__":
    main()
