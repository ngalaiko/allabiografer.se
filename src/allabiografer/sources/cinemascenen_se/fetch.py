"""Capture Cinemascenen's city programmes and linked film details."""

import logging
from collections import defaultdict

from opentelemetry._logs import SeverityNumber
from requests import RequestException

from allabiografer.sources.cinemascenen_se.site import _SITES, _URL, _showtimes
from allabiografer.telemetry import build_log, span

from ...schedule import checked
from .._shared import capture, stable_key
from .parse import movie_url, venue_id

log = logging.getLogger(__name__)


def fetch_pages(session, inputs, today, *, selectors=None):
    films = defaultdict(set)
    checked(selectors, {venue_id(slug) for slug, _, _ in _SITES})
    with span("Capture Cinemascenen city programmes"):
        for slug, city, _ in _SITES:
            if selectors is not None and venue_id(slug) not in selectors:
                continue
            path = inputs / f"programme-{slug}.html"
            capture(session, f"{_URL}{slug}/", path)
            for film, _ in _showtimes(path.read_text(encoding="utf-8"), city):
                if film.url:
                    films[movie_url(film.url, slug)].add(film.url)
    with span("Capture Cinemascenen film details", **{"source.film.count": len(films)}):
        failed_requests = missing_films = 0
        for canonical, links in sorted(films.items()):
            for url in sorted(links):
                try:
                    capture(session, url, inputs / f"movie-{stable_key(canonical)}.html")
                except RequestException as exc:
                    failed_requests += 1
                    log.warning("Cinemascenen detail %s unavailable: %s", url, exc)
                else:
                    break
            else:
                missing_films += 1
        if failed_requests:
            build_log(
                "Cinemascenen film detail requests failed",
                severity=SeverityNumber.WARN,
                **{"source.request.failed": failed_requests, "source.film.details_missing": missing_films},
            )
