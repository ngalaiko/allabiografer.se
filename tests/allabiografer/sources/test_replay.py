"""Each adapter reads its saved pages into exactly the rows saved with them.

A failure means a reader changed what it makes of a site. If the change is intended,
`nix run .#fixture -- update <adapter>` records the new rows; review them in the diff.
"""

import json
from datetime import date
from pathlib import Path

import pytest

from allabiografer import fixtures

ADAPTERS = sorted(
    path.name
    for path in (Path(fixtures.__file__).parent / "sources").iterdir()
    if path.is_dir() and not path.name.startswith("_")
)


def test_every_adapter_has_a_fixture():
    assert sorted(path.name for path in fixtures.ROOT.iterdir() if path.is_dir()) == ADAPTERS


def test_svenskabio_keeps_disabled_showtime_without_booking(tmp_path):
    day = date(2026, 12, 16)
    capture = tmp_path / "programme-3-all.json"
    payload = {
        "date": day.isoformat(),
        "dateOptions": [{"value": day.isoformat()}],
        "html": """
        <article class="em-block-showtime-movie-card em-block-showtime-movie-card--disabled"
                 data-showtime-id="3155_sv">
          <time class="em-block-showtime-movie-card__time" datetime="2026-12-16T18:30:00+01:00"></time>
          <span class="em-block-showtime-movie-card__screen">Salong 7</span>
          <h2 class="em-block-showtime-movie-card__title">
            <a href="https://svenskabio.se/filmer/example/">Example</a>
          </h2>
          <span class="em-block-showtime-movie-card__tickets">Biljetter</span>
        </article>
        """,
    }
    capture.write_text(json.dumps(payload))
    (row,) = fixtures.snapshot("svenskabio_se", tmp_path, day)
    assert (row["show"], row["ticket"]) == ("3-3155", "")

    payload["html"] = payload["html"].replace(" em-block-showtime-movie-card--disabled", "")
    capture.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="missing booking link"):
        fixtures.snapshot("svenskabio_se", tmp_path, day)


def test_roxy_uses_programme_when_movie_details_are_empty(tmp_path):
    day = date(2026, 12, 22)
    show = {
        "show_locked": 0,
        "title": "Wallace & Gromit",
        "show_time": "2026-12-26T11:00:00Z",
        "movie_id": 7569,
        "running_time": 52,
        "rating_name": "Barntillåten",
    }
    programme = [show | {"show_time_id": show_id} for show_id in (62591, 62592)]
    (tmp_path / "programme.json").write_text(json.dumps({"resultCode": 0, "data": programme}))
    (tmp_path / "movie-7569.json").write_text(json.dumps({"resultCode": 0, "data": []}))

    rows = fixtures.snapshot("roxy_bio", tmp_path, day)

    assert {row["ticket"] for row in rows} == {
        "https://boka.roxy.bio/#/book/62591",
        "https://boka.roxy.bio/#/book/62592",
    }
    for row in rows:
        assert row["capture"] == "programme.json"
        assert row["fields"]["name"] == "Wallace & Gromit"
        assert row["fields"]["duration"] == "PT52M"
        assert row["fields"]["contentRating"] == "Barntillåten"


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_adapter_reads_its_saved_pages(adapter, tmp_path):
    day = fixtures.unpack(adapter, tmp_path)

    rows = fixtures.snapshot(adapter, tmp_path, day)

    assert rows, "a fixture lists screenings"
    if rows != fixtures.saved(adapter)["rows"]:
        diff = "\n".join(fixtures.diff(adapter)[:80])
        pytest.fail(f"{adapter} reads its pages differently:\n{diff}", pytrace=False)


@pytest.mark.parametrize("adapter", ADAPTERS)
def test_every_screening_names_the_files_it_was_read_from(adapter, tmp_path):
    fixtures.unpack(adapter, tmp_path)
    files = {path.name for path in tmp_path.iterdir()}

    for row in fixtures.saved(adapter)["rows"]:
        assert row["capture"] in files, json.dumps(row, ensure_ascii=False)
        assert set(row["listing"]) <= files, json.dumps(row, ensure_ascii=False)
