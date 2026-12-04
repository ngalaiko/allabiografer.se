"""Read dated screenings from Saga Bio Karlskoga's film posts."""

import logging
import re
from datetime import datetime
from urllib.parse import urljoin

from .._shared import STOCKHOLM, facts, movie_fields, read_page, stable_key
from .fetch import BASE, PAGES

log = logging.getLogger(__name__)
_SHOWTIMES = re.compile(r"^(\w+)\s+(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}(?:\s*&\s*\d{2}:\d{2})*)$")
_RUNTIME = re.compile(r"(?:(\d+)\s*tim\s*)?(?:(\d+)\s*min)?")
_VENUE = (None, "Saga Bio", "Centralplan 7", "Karlskoga")


def rows(inputs, today):
    seen = set()
    for name, slug in PAGES.items():
        page = read_page(inputs / name)
        articles = page.select("article.post")
        if not articles:
            raise ValueError(f"Saga Bio: missing film listings at {BASE + slug}")
        for article in articles:
            link = article.select_one(".entry-title a[href]")
            excerpt = article.select_one(".entry-excerpt")
            if link is None or excerpt is None:
                raise ValueError(f"Saga Bio: unreadable film listing at {BASE + slug}")
            title = link.get_text(" ", strip=True)
            url = urljoin(BASE, link["href"])
            metadata = {}
            for label in excerpt.select("li > b"):
                value = label.parent.get_text(" ", strip=True).removeprefix(label.get_text(" ", strip=True))
                value = value.lstrip(" –")
                if value and value != "Ej angivet":
                    metadata[label.get_text(" ", strip=True)] = value
            runtime = 0
            if length := _RUNTIME.fullmatch(metadata.get("Speltid", "")):
                hours, minutes = length.groups()
                runtime = 60 * int(hours or 0) + int(minutes or 0)
            release = metadata.get("Premiärdatum", "")
            # Regular and Monday screenings can have separate posts for the same film.
            movie_id = stable_key(title.casefold(), release)
            paragraphs = [p.get_text(" ", strip=True) for p in excerpt.find_all("p", recursive=False)]
            summary = next((p for p in paragraphs if p and not _SHOWTIMES.fullmatch(p)), "")
            image = article.select_one("img[data-src]")
            fields = movie_fields(
                title,
                url,
                summary,
                runtime or None,
                {"director": re.split(r",\s*|\s+och\s+", metadata["Regi"])} if "Regi" in metadata else None,
                year=release,
                alternate=metadata.get("Originaltitel", ""),
                genre=metadata.get("Genre", "").split(","),
                rating=metadata.get("Åldersgräns", ""),
                image=urljoin(BASE, image["data-src"]) if image else "",
            )
            for text in paragraphs:
                if not (line := _SHOWTIMES.fullmatch(text)):
                    continue
                weekday, day, clocks = line.groups()
                # The surrounding programme dates place this specific Monday on 7 December.
                if (weekday, day) == ("Måndag", "2026-17-07"):
                    day = "2026-12-07"
                for clock in clocks.split("&"):
                    try:
                        start = datetime.fromisoformat(f"{day}T{clock.strip()}").replace(tzinfo=STOCKHOLM)
                    except ValueError:
                        log.warning("Saga Bio: invalid screening time %r at %s", text, url)
                        continue
                    show_id = stable_key(movie_id, start.isoformat())
                    if start.date() < today or show_id in seen:
                        continue
                    seen.add(show_id)
                    yield _VENUE, show_id, start, url, *facts(), movie_id, name, fields, name
