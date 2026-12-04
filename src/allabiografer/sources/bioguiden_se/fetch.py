"""Capture Bioguiden programmes for its assigned cinemas, and each film's gallery poster."""

import logging
import re

from requests import RequestException

from allabiografer.sources.bioguiden_se.site import _BASE, _SITES, gallery, poster

from ...schedule import checked
from .._shared import capture, stable_key

log = logging.getLogger(__name__)
_MOVIE = re.compile(r"filmfokus\.aspx\?movieid=([0-9a-f-]{36})")


def fetch_pages(session, inputs, today, *, selectors=None):
    checked(selectors, {stable_key(url) for url in _SITES})
    movies = {}
    for url, venue in _SITES.items():
        if selectors is not None and stable_key(url) not in selectors:
            continue
        try:
            page = capture(session, url, inputs / f"programme-{stable_key(url)}.html")
        except (RequestException, UnicodeError) as exc:
            log.warning("Bioguiden: cannot download programme for %s (%s) at %s: %s", venue.name, venue.city, url, exc)
            continue
        for link in page.select("#SearchResultDetails a[href*='filmfokus.aspx']"):
            if found := _MOVIE.search(link["href"]):
                movies.setdefault(found[1], f"{_BASE}{link['href']}")
    for movie_id, url in movies.items():
        try:
            film = capture(session, url, inputs / f"film-{movie_id}.html")
        except (RequestException, UnicodeError) as exc:
            log.warning("Bioguiden: film details unavailable at %s: %s", url, exc)
            continue
        if not (images := gallery(str(film))):
            continue
        try:
            # Without its film page as referrer, Bioguiden serves a "Bild saknas" placeholder.
            response = session.get(images[0], headers={"Referer": url}, timeout=30)
            response.raise_for_status()
            # Only a portrait within its canvas is a poster; other gallery images are stills.
            if not response.headers.get("Content-Type", "").lower().startswith("image/"):
                continue
            cropped = poster(response.content)
        except OSError as exc:
            log.warning("Bioguiden: poster unavailable at %s: %s", images[0], exc)
            continue
        if cropped:
            path = inputs / f"poster-{movie_id}.jpg"
            path.write_bytes(cropped)
            if note := getattr(session, "note", None):
                note(path.name, images[0], "image/jpeg")
