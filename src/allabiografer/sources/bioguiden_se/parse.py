"""Replay Bioguiden programmes without network or TMDB."""

import logging
from dataclasses import replace
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from requests import Response

from allabiografer.model import Film, Venue
from allabiografer.movie_fields import film_fields
from allabiografer.sources.bioguiden_se.site import _SITES, _parse_pages, facts

from .._shared import STOCKHOLM, stable_key

log = logging.getLogger(__name__)


def rows(inputs, today):
    sites = {url: venue for url, venue in _SITES.items() if (inputs / f"programme-{stable_key(url)}.html").is_file()}

    def get(url):
        response = Response()
        response.status_code = 200
        response._content = (inputs / f"programme-{stable_key(url)}.html").read_bytes()
        return response

    films = {}
    for url, venue in sites.items():
        try:
            # A malformed row must not replace the previous programme with a partial one.
            items = list(_parse_pages(get, sites={url: venue}))
        except (ValueError, KeyError) as exc:
            log.warning("Bioguiden: cannot read programme for %s (%s) at %s: %s", venue.name, venue.city, url, exc)
            continue
        venue_key = stable_key(url)
        for item in items:
            if isinstance(item, Film):
                films.setdefault(item.key, item)
            elif not isinstance(item, Venue) and item.date >= today:
                film = films[item.film_key]
                movie_id = parse_qs(urlsplit(film.url).query)["movieid"][0]
                start = datetime.combine(item.date, item.time, STOCKHOLM)
                yield (
                    (venue_key, item.cinema_name, venue.address, item.city),
                    stable_key(venue_key, item.film_key, start.isoformat(), item.screen),
                    start,
                    item.ticket_url,
                    item.version,
                    item.presentation,
                    stable_key(film.key),
                    f"programme-{venue_key}.html",
                    film_fields(
                        replace(film, **facts(page.read_bytes()))
                        if (page := inputs / f"film-{movie_id}.html").is_file()
                        else film,
                        image=poster.name if (poster := inputs / f"poster-{movie_id}.jpg").is_file() else "",
                    ),
                    f"programme-{venue_key}.html",
                )
