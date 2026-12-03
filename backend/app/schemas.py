from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CategoryID = Annotated[int, Field(ge=1, le=32767)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
Radius = Annotated[float, Field(gt=0, le=500000)]
SearchLimit = Annotated[int, Field(ge=1, le=50)]


class Pagination(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2147483647)


class Filters(BaseModel):
    category_id: CategoryID | None = None
    destination_id: UUID | None = None


class CatalogQuery(Pagination, Filters):
    pass


class NearbyQuery(CatalogQuery):
    lat: Latitude
    lon: Longitude
    radius_m: Radius

    def geo(self):
        return self.lat, self.lon, self.radius_m


class SemanticQuery(Filters):
    model_config = ConfigDict(str_strip_whitespace=True)
    q: str = Field(min_length=1, max_length=500)
    lat: Latitude | None = None
    lon: Longitude | None = None
    radius_m: Radius | None = None
    limit: SearchLimit = 10

    @model_validator(mode="after")
    def check_geo(self):
        provided = sum(value is not None for value in (self.lat, self.lon, self.radius_m))
        if provided not in (0, 3):
            raise ValueError("Provide lat, lon and radius_m together.")
        return self

    def geo(self):
        return (self.lat, self.lon, self.radius_m) if self.lat is not None else None


class Category(BaseModel):
    id: int
    slug: str
    name: str


class Place(BaseModel):
    id: UUID
    name: str
    description: str | None
    rating_count: int
    rating_average: float | None
    ratings_updated_at: datetime | None


class Destination(Place):
    region: str
    country_code: str
    lat: float | None
    lon: float | None


class Poi(Place):
    destination_id: UUID
    category_id: int
    lat: float
    lon: float


class NearbyPoi(Poi):
    distance_m: float


class RankedPoi(Poi):
    score: float


class Page[T](BaseModel):
    items: list[T]
    next_offset: int | None


class Review(BaseModel):
    id: str
    user_id: UUID | None
    rating: int
    comment: str
    language: str | None = None
    created_at: datetime


class Detail[T](BaseModel):
    item: T
    recent_reviews: list[Review] | None
    reviews_status: Literal["available", "unavailable"]


class Recommendation(Poi):
    score: float | None = None


class Recommendations(BaseModel):
    strategy: Literal["personalized", "preferences", "popular"]
    degraded_sources: list[Literal["mongodb", "qdrant"]]
    items: list[Recommendation]


class ProfileInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    display_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+$")

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        return value.lower()


class DemoUser(BaseModel):
    id: UUID
    display_name: str


class Profile(DemoUser):
    email: str
    created_at: datetime
    updated_at: datetime


class Preferences(BaseModel):
    category_ids: list[CategoryID] = Field(max_length=100)


class FavoriteDestination(Destination):
    saved_at: datetime


TargetType = Literal["poi", "destination"]
RatingRefresh = Literal["updated", "pending", "reconciliation_required"]


class ReviewContent(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    rating: int = Field(ge=1, le=5)
    comment: str = Field(min_length=1, max_length=3000)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$", max_length=16)


class ReviewCreate(ReviewContent):
    target_type: TargetType
    target_id: UUID


class ManagedReview(Review):
    target_type: TargetType
    target_id: UUID
    updated_at: datetime


class ReviewMutation(BaseModel):
    review: ManagedReview
    rating_refresh: RatingRefresh


class ReviewDeletion(BaseModel):
    id: str
    rating_refresh: RatingRefresh


class PoiViewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    poi_id: UUID


class PoiViewDetails(BaseModel):
    source: str | None = None
    view_duration_s: int | None = None


class SearchDetails(BaseModel):
    query_text: str
    result_count: int | None = None


class PoiViewEvent(BaseModel):
    id: str
    event_type: Literal["poi_view"]
    poi_id: UUID
    created_at: datetime
    details: PoiViewDetails


class SemanticSearchEvent(BaseModel):
    id: str
    event_type: Literal["semantic_search"]
    created_at: datetime
    details: SearchDetails


ActivityEvent = Annotated[PoiViewEvent | SemanticSearchEvent, Field(discriminator="event_type")]
