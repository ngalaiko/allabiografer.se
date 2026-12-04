import io
import shutil
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import contents
from PIL import Image
from requests import Response

from allabiografer import pipeline
from allabiografer.merge import build
from allabiografer.schedule import feeds
from allabiografer.sources._shared import stable_key
from allabiografer.sources.bioguiden_se.parse import rows
from allabiografer.sources.bioguiden_se.site import gallery, poster

FIXTURES = Path(__file__).parents[1] / "fixtures" / "bioguiden_se"
SANKT_JORGEN = "https://www.bioguiden.se/biografer.aspx?cityid=227&theatreid=c12ff623-32f1-41a8-9288-c215cc1de994"
VARBERG = "https://www.bioguiden.se/biografer.aspx?cityid=37&theatreid=93a5d081-ee80-4e0d-8cf6-5b1fd61c58f6"
PRADA = "8b4577f1-fdaf-4702-a12c-9d10c71a070d"


def test_the_poster_is_the_first_gallery_image_without_its_canvas():
    html = (FIXTURES / "film.html").read_text()
    assert gallery(html)[0] == "https://www.bioguiden.se/image.aspx?id=44b3cf4a-69d1-42b0-a50f-aebfcc796a88"

    with Image.open(io.BytesIO(poster((FIXTURES / "poster.jpg").read_bytes()))) as found:
        assert found.size == (280, 400)
    # Other gallery images are stills.
    assert poster((FIXTURES / "still.jpg").read_bytes()) is None


def test_movies_use_the_captured_poster_not_the_listing_thumbnail(tmp_path):
    shutil.copy(FIXTURES / "programme.html", tmp_path / f"programme-{stable_key(SANKT_JORGEN)}.html")
    (tmp_path / f"poster-{PRADA}.jpg").write_bytes(poster((FIXTURES / "poster.jpg").read_bytes()))

    movies = {row[8]["name"]: row[8] for row in rows(tmp_path, date(2026, 11, 26))}

    assert movies["Djävulen bär Prada 2"]["image"] == f"poster-{PRADA}.jpg"
    # The listing's 150x90 thumbnails are banners, not posters.
    assert all("image" not in movie for name, movie in movies.items() if name != "Djävulen bär Prada 2")


def test_movies_carry_the_film_pages_facts(tmp_path):
    from allabiografer.sources.bioguiden_se.site import facts

    found = facts((FIXTURES / "film.html").read_text())

    assert found == {"directors": ["Steven Spielberg"], "title_original": "E.T. the Extra-Terrestrial"}


def test_a_programme_with_nothing_selected_is_identified_by_its_address(tmp_path):
    overkalix = "https://www.bioguiden.se/biografer.aspx?cityid=91&theatreid=df7b68d4-44d9-4d99-b508-e4bf79b1444b"
    shutil.copy(FIXTURES / "unselected.html", tmp_path / f"programme-{stable_key(overkalix)}.html")

    found = list(rows(tmp_path, date(2026, 11, 26)))

    assert found
    assert {row[0][1] for row in found} == {"Överkalix Bio"}


def test_a_programme_selecting_the_previously_visited_cinema_is_identified_by_its_address(tmp_path):
    # One session fetches every programme; the dropdown can keep the previous cinema (Älvdalen).
    overkalix = "https://www.bioguiden.se/biografer.aspx?cityid=91&theatreid=df7b68d4-44d9-4d99-b508-e4bf79b1444b"
    shutil.copy(FIXTURES / "stale-selection.html", tmp_path / f"programme-{stable_key(overkalix)}.html")

    found = list(rows(tmp_path, date(2026, 11, 26)))

    assert {row[0][1] for row in found} == {"Överkalix Bio"}


@pytest.mark.parametrize("varberg", ["no screenings", "invalid screening", "HTTP 502"])
def test_one_venue_does_not_prevent_the_other_from_refreshing(graph, parsed, monkeypatch, caplog, varberg):
    day = date(2026, 12, 1)
    adapter = "bioguiden_se"
    registry = feeds(graph.root)
    selected = [registry[name] for name in ("Varbergs Teater", "Sankt Jörgen Park Biografen")]
    previous, _ = build(
        graph,
        None,
        [
            parsed(
                graph,
                adapter,
                ["Varbergs Teater"],
                {"heat": ({"name": "Heat"}, [("Varbergs Teater", "2026-12-03T19:00:00+01:00")])},
            )
        ],
        day,
    )
    programme = (FIXTURES / "programme.html").read_text()
    empty = """
        <select id="SearchTheatreDropDown"><option selected value="">Välj biograf</option></select>
        <div id="biografinfo"><h2>Varbersg Teater</h2></div>
        <div id="biografadress"><address>Engelbrekstgatan 7<br>Varberg</address></div>
        <span id="NoResultsLiteral">Vi kunde inte hitta någon visning de närmaste dagarna på vald biograf.</span>
    """
    malformed = programme.replace(
        "227|c12ff623-32f1-41a8-9288-c215cc1de994", "37|93a5d081-ee80-4e0d-8cf6-5b1fd61c58f6"
    ).replace("2026-12-12 19:00", "2026-12-12 29:00", 1)
    pages = {SANKT_JORGEN: programme, VARBERG: empty if varberg == "no screenings" else malformed}

    def get(url, **kwargs):
        response = Response()
        response.url = url
        response.status_code = 502 if url != SANKT_JORGEN and varberg == "HTTP 502" else 200
        response._content = pages.get(url, "").encode()
        return response

    monkeypatch.setattr(pipeline._http, "session", lambda: nullcontext(SimpleNamespace(headers={}, get=get)))
    captured = pipeline.fetch(graph, adapter, selected, day)
    merged, warnings = build(graph, previous, [pipeline.parse(graph, adapter, captured)], day)

    _, screenings = contents(graph, merged)
    assert {show["startDate"] for show in screenings if "Varbergs" in show["location"]["@id"]} == {
        "2026-12-03T19:00:00+01:00"
    }
    assert ("Djävulen bär Prada 2", "2026-12-06T19:00:00+01:00") in {
        (show["name"], show["startDate"]) for show in screenings if "Sankt" in show["location"]["@id"]
    }
    assert warnings == {"Varbergs Teater": "read no screenings; kept the 1 listed before"}
    if varberg == "no screenings":
        assert "Bioguiden: no programme for Varbergs Teater" in caplog.text
