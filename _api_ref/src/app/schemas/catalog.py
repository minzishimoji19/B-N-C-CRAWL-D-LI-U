"""Typed response schemas for cinema catalog, movie catalog, and showtime endpoints."""

from pydantic import BaseModel, Field

from app.integrations.cgv.normalized_models import (
    NormalizedCinema,
    NormalizedMovie,
    NormalizedShowtime,
)
from app.schemas.common import ResponseMeta


class CinemaSpecialSchema(BaseModel):
    """Normalized special auditorium feature in public API responses."""

    id: int
    code: str
    title: str | None = None
    small_image: str
    main_image: str


class CinemaSchema(BaseModel):
    """Normalized CGV cinema catalog item."""

    cinema_id: str
    cinema_code: str
    cinema_name: str
    address: str
    city: str
    latitude: str
    longitude: str
    is_gerp: bool
    specials: list[CinemaSpecialSchema] = Field(default_factory=list)

    @classmethod
    def from_normalized(cls, cinema: NormalizedCinema) -> "CinemaSchema":
        return cls(
            cinema_id=cinema.cinema_id,
            cinema_code=cinema.cinema_code,
            cinema_name=cinema.cinema_name,
            address=cinema.address,
            city=cinema.city,
            latitude=cinema.latitude,
            longitude=cinema.longitude,
            is_gerp=cinema.is_gerp,
            specials=[
                CinemaSpecialSchema(
                    id=sp.id,
                    code=sp.code,
                    title=sp.title,
                    small_image=sp.small_image,
                    main_image=sp.main_image,
                )
                for sp in cinema.specials
            ],
        )


class CinemaListData(BaseModel):
    """Payload containing normalized cinemas."""

    items: list[CinemaSchema] = Field(default_factory=list)
    total: int


class CinemaListApiResponse(BaseModel):
    """Standard API envelope for GET /api/v1/cinemas."""

    data: CinemaListData
    meta: ResponseMeta


class MovieSchema(BaseModel):
    """Normalized CGV movie catalog item."""

    movie_id: str
    sku: str
    title: str
    thumbnail: str
    release_date: str | None = None
    trailer: str | None = None
    category_id: int
    category: str
    rating_code: str
    rating_icon: str
    duration_minutes: int
    is_booking: bool
    is_sneakshow: bool
    is_new: bool
    showing_date: str
    codes: str

    @classmethod
    def from_normalized(cls, movie: NormalizedMovie) -> "MovieSchema":
        return cls(
            movie_id=movie.movie_id,
            sku=movie.sku,
            title=movie.title,
            thumbnail=movie.thumbnail,
            release_date=movie.release_date,
            trailer=movie.trailer,
            category_id=movie.category_id,
            category=movie.category,
            rating_code=movie.rating_code,
            rating_icon=movie.rating_icon,
            duration_minutes=movie.duration_minutes,
            is_booking=movie.is_booking,
            is_sneakshow=movie.is_sneakshow,
            is_new=movie.is_new,
            showing_date=movie.showing_date,
            codes=movie.codes,
        )


class MovieListData(BaseModel):
    """Payload containing normalized movies."""

    items: list[MovieSchema] = Field(default_factory=list)
    total: int


class MovieListApiResponse(BaseModel):
    """Standard API envelope for GET /api/v1/movies."""

    data: MovieListData
    meta: ResponseMeta


class ShowtimeSchema(BaseModel):
    """Normalized CGV showtime session."""

    session_id: str
    cinema_id: str
    cinema_name: str | None = None
    city: str | None = None
    movie_id: str | None = None
    movie_sku: str | None = None
    movie_title: str | None = None
    show_date: str
    start_time: str
    end_time: str
    room_name: str
    theater: str
    format_name: str
    language_code: str
    cinema_type: str
    showing_type: str
    remaining_seats: int
    is_booking: bool
    showing_date_time: str

    @classmethod
    def from_normalized(cls, showtime: NormalizedShowtime) -> "ShowtimeSchema":
        return cls(
            session_id=showtime.session_id,
            cinema_id=showtime.cinema_id,
            cinema_name=showtime.cinema_name,
            city=showtime.city,
            movie_id=showtime.movie_id,
            movie_sku=showtime.movie_sku,
            movie_title=showtime.movie_title,
            show_date=showtime.show_date,
            start_time=showtime.start_time,
            end_time=showtime.end_time,
            room_name=showtime.room_name,
            theater=showtime.theater,
            format_name=showtime.format_name,
            language_code=showtime.language_code,
            cinema_type=showtime.cinema_type,
            showing_type=showtime.showing_type,
            remaining_seats=showtime.remaining_seats,
            is_booking=showtime.is_booking,
            showing_date_time=showtime.showing_date_time,
        )


class ShowtimeListData(BaseModel):
    """Payload containing normalized showtimes for a given query date."""

    items: list[ShowtimeSchema] = Field(default_factory=list)
    total: int
    query_date: str


class ShowtimeListApiResponse(BaseModel):
    """Standard API envelope for showtime queries."""

    data: ShowtimeListData
    meta: ResponseMeta
