"""Demo profile, preference, favourites, activity and review endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response

from backend.app import schemas

router = APIRouter(prefix="/users")
Pagination = Annotated[schemas.Pagination, Query()]
ReviewID = Annotated[str, Path(pattern=r"^[0-9a-fA-F]{24}$")]


def page(rows, query):
    return {"items": rows[:query.limit],
            "next_offset": query.offset + query.limit if len(rows) > query.limit else None}


@router.get("", response_model=schemas.Page[schemas.DemoUser], tags=["W10"])
def list_profiles(request: Request, query: Pagination):
    return page(request.app.state.accounts.list_profiles(query.limit + 1, query.offset), query)


@router.post("", response_model=schemas.Profile, status_code=201, tags=["W10"])
def create_profile(request: Request, payload: schemas.ProfileInput):
    return request.app.state.accounts.create_profile(payload)


@router.get("/{user_id}", response_model=schemas.Profile, tags=["W10"])
def profile(request: Request, user_id: UUID):
    return request.app.state.accounts.profile(user_id)


@router.put("/{user_id}", response_model=schemas.Profile, tags=["W10"])
def update_profile(request: Request, user_id: UUID, payload: schemas.ProfileInput):
    return request.app.state.accounts.update_profile(user_id, payload)


@router.get("/{user_id}/preferences", response_model=schemas.Preferences, tags=["W07"])
def preferences(request: Request, user_id: UUID):
    return request.app.state.accounts.preferences(user_id)


@router.put("/{user_id}/preferences", response_model=schemas.Preferences, tags=["W07"])
def replace_preferences(request: Request, user_id: UUID, payload: schemas.Preferences):
    return request.app.state.accounts.replace_preferences(user_id, payload.category_ids)


@router.get("/{user_id}/favorites/destinations", response_model=schemas.Page[schemas.FavoriteDestination], tags=["W06"])
def favorites(request: Request, user_id: UUID, query: Pagination):
    return page(request.app.state.accounts.favorites(user_id, query.limit + 1, query.offset), query)


@router.put("/{user_id}/favorites/destinations/{destination_id}", status_code=204, tags=["W06"])
def save_favorite(request: Request, user_id: UUID, destination_id: UUID):
    request.app.state.accounts.save_favorite(user_id, destination_id)
    return Response(status_code=204)


@router.delete("/{user_id}/favorites/destinations/{destination_id}", status_code=204, tags=["W06"])
def remove_favorite(request: Request, user_id: UUID, destination_id: UUID):
    request.app.state.accounts.remove_favorite(user_id, destination_id)
    return Response(status_code=204)


@router.get("/{user_id}/activity", response_model=schemas.Page[schemas.ActivityEvent], tags=["W09"])
def activity(request: Request, user_id: UUID, query: Pagination):
    return page(request.app.state.interactions.activity(user_id, query.limit + 1, query.offset), query)


@router.post("/{user_id}/activity/poi-views", response_model=schemas.PoiViewEvent, status_code=201, tags=["W09"])
def record_view(request: Request, user_id: UUID, payload: schemas.PoiViewInput):
    return request.app.state.interactions.record_view(user_id, payload.poi_id)


@router.get("/{user_id}/reviews", response_model=schemas.Page[schemas.ManagedReview], tags=["W08"])
def reviews(request: Request, user_id: UUID, query: Pagination):
    return page(request.app.state.interactions.list_reviews(user_id, query.limit + 1, query.offset), query)


@router.post("/{user_id}/reviews", response_model=schemas.ReviewMutation, status_code=201, tags=["W08"])
def create_review(request: Request, user_id: UUID, payload: schemas.ReviewCreate):
    return request.app.state.interactions.create_review(user_id, payload)


@router.put("/{user_id}/reviews/{review_id}", response_model=schemas.ReviewMutation, tags=["W08"])
def update_review(request: Request, user_id: UUID, review_id: ReviewID, payload: schemas.ReviewContent):
    return request.app.state.interactions.update_review(user_id, review_id, payload)


@router.delete("/{user_id}/reviews/{review_id}", response_model=schemas.ReviewDeletion, tags=["W08"])
def delete_review(request: Request, user_id: UUID, review_id: ReviewID):
    return request.app.state.interactions.delete_review(user_id, review_id)
