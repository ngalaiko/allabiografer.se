"""Capture Roxy Bio's My Cloud Cinema schedule and movie API responses."""

from allabiografer.sources.roxy_bio.site import _BASE, _showtimes

from .._shared import capture_json, single


def response_rows(payload, capture):
    if payload["resultCode"] != 0:
        raise ValueError(f"Roxy Bio {capture} returned resultCode {payload['resultCode']}")
    return payload["data"]


def fetch_pages(session, inputs, today, *, selectors=None):
    single(selectors)
    programme = capture_json(
        session,
        f"{_BASE}/webservices/show_times/getShowTimesDays",
        inputs / "programme.json",
        params={"cinema_id": 12, "date": today.isoformat(), "number_of_days": 35},
    )
    rows = _showtimes(response_rows(programme, "programme.json"))
    for movie_id in dict.fromkeys(int(row["movie_id"]) for row in rows):
        name = f"movie-{movie_id}.json"
        data = capture_json(
            session,
            f"{_BASE}/webservices/movies/getMovieDetails",
            inputs / name,
            params={"cinema_id": 12, "movie_id": movie_id},
        )
        details = response_rows(data, name)
        if details != [] and not any(int(row["movie_id"]) == movie_id for row in details):
            raise ValueError(f"Roxy Bio details missing in {name}")
