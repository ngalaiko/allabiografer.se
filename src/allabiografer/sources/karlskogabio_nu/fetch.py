"""Capture Saga Bio's regular, upcoming and Monday film listings."""

from .._shared import capture, single
from . import SITE

BASE = f"https://{SITE}/"
PAGES = {"programme.html": "", "monday.html": "mandagsfilmer/", "upcoming.html": "kommande/"}


def fetch_pages(session, inputs, today, *, selectors=None):
    single(selectors)
    for name, slug in PAGES.items():
        capture(session, BASE + slug, inputs / name)
