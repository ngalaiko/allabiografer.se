import io
from datetime import date, datetime
from xml.etree import ElementTree

from bs4 import BeautifulSoup
from PIL import Image

from allabiografer.graph import DATA
from allabiografer.merge import merge_datasets
from allabiografer.render import render, site_data
from allabiografer.site import pages

DAY = date(2026, 12, 1)
STATIC = DATA.parents[1] / "src" / "allabiografer" / "site" / "static" / "i"
ENGLISH = {"inLanguage": ["en"], "subtitleLanguage": ["sv"]}


def test_render_writes_pages_from_the_merged_dataset(graph, parsed, tmp_path):
    buffer = io.BytesIO()
    Image.new("RGB", (1000, 1500), "teal").save(buffer, "PNG")
    poster = graph.put_bytes(buffer.getvalue(), "image/png", name="poster.png")
    preview = (
        "På en avlägsen planet drömmer en ung arvtagare om ett annat liv. När hans familj får i uppdrag att styra "
        "ökenvärlden Arrakis måste han välja vem han s"
    )
    overview = preview + "ka lita på."
    short_overview = (
        "En ung musiker återvänder hem till skärgården när hennes bror försvinner. "
        "Sökandet över öarna tvingar henne att ompröva allt hon trodde om sin familj."
    )
    films = {
        "a": (
            {
                "name": "Dune",
                "image": graph.ref(poster),
                "genre": ["Drama"],
                "duration": "PT150M",
                "description": overview,
            },
            [("Bio Rio", "2026-12-02T18:00:00+01:00", ENGLISH), ("Aspen", "2026-12-03T20:00:00+01:00", ENGLISH)],
        ),
        "b": ({"name": "Gammal film", "description": short_overview}, [("Aspen", "2026-11-20T20:00:00+01:00")]),
    }
    merged = merge_datasets(graph, None, [parsed(graph, "x", ["Bio Rio", "Aspen"], films)], DAY)
    out = tmp_path / "www"

    render(graph, merged, out, today=DAY)

    # The styles and scripts are published unchanged.
    assert (out / "i" / "style.css").read_bytes() == (STATIC / "style.css").read_bytes()
    cinema = (out / "stad" / "stockholm" / "bio-rio" / "index.html").read_text()
    footer = BeautifulSoup(cinema, "html.parser").footer
    assert footer.select_one('a[href="/om/"]')
    assert footer.get_text(strip=True) == "Om sidan"
    about = BeautifulSoup((out / "om" / "index.html").read_text(), "html.parser")
    assert about.select_one('main a[href="mailto:nikita@galaiko.rocks?subject=allabiografer.se"]')
    assert about.select_one('a[href="https://allekinos.de/"]')
    assert about.select_one('main a[href="https://tonsky.me/blog/allekinos/"]').text == "Nikita Tonsky"
    assert about.select_one('main a[href="https://tangled.org/galaiko.rocks/allabiografer.se"]')
    logo = about.select_one('a[href="https://www.themoviedb.org/"] img')
    assert (out / logo["src"].lstrip("/")).is_file()
    notice = "This product uses the TMDB API but is not endorsed or certified by TMDB."
    assert notice in about.text
    assert notice in (out / "om" / "index.md").read_text()
    assert 'class="schedule-film"' in cinema
    assert ">18:00<" in cinema
    assert "Engelskt tal • Svensk text" in cinema
    film = out / "film" / "dune" / "index.html"
    for programme in (cinema, film.read_text()):
        synopsis = BeautifulSoup(programme, "html.parser").select_one(".synopsis")
        assert synopsis.get_text() == preview + "..."
        assert synopsis["title"] == overview
    assert overview in film.with_suffix(".md").read_text()
    assert (out / "stad" / "stockholm" / "genre" / "drama" / "index.html").is_file()
    sitemap = ElementTree.parse(out / "sitemap.xml")
    assert sitemap.findtext(".//{*}loc[.='https://allabiografer.se/film/dune/']") == (
        "https://allabiografer.se/film/dune/"
    )
    assert sitemap.findall(".//{*}lastmod") == []  # A render date is not a page's last significant update.
    # A film without upcoming screenings keeps its page, listed nowhere else.
    old_film = (out / "film" / "gammal-film" / "index.html").read_text()
    assert "Inga kommande visningar publicerade." in old_film
    assert BeautifulSoup(old_film, "html.parser").select_one(".synopsis").get_text() == short_overview
    assert not (out / "stad" / "stockholm" / "film" / "gammal-film").exists()
    # No iCalendar feeds; Schema.org JSON-LD only.
    assert not list(out.rglob("*.ics"))
    assert (out / "film" / "dune" / "index.jsonld").is_file()
    # Resized posters are files in the site; the store keeps only the original.
    posters = sorted((out / "posters").iterdir())
    assert len(posters) == 4
    assert not any(poster.is_symlink() for poster in posters)
    # Poster, the films' pages, two dataset documents and the published pages.
    assert len(list((tmp_path / "assets").iterdir())) == 6
    with Image.open(next(link for link in posters if "-" not in link.stem)) as image:
        assert (image.format, image.size) == ("WEBP", (250, 354))


def test_programme_shares_one_film_overview_across_versions(graph, parsed, tmp_path):
    films = {
        "a": (
            {"name": "Dune", "description": "Arrakis"},
            [
                ("Bio Rio", "2026-12-02T15:00:00+01:00", ENGLISH),
                ("Bio Rio", "2026-12-02T18:00:00+01:00", ENGLISH | {"videoFormat": ["70 mm"]}),
                ("Aspen", "2026-12-02T21:00:00+01:00", ENGLISH | {"videoFormat": ["IMAX"]}),
            ],
        )
    }
    merged = merge_datasets(graph, None, [parsed(graph, "x", ["Bio Rio", "Aspen"], films)], DAY)
    out = tmp_path / "www"
    render(graph, merged, out, today=DAY)

    for path in ("film/dune", "stad/stockholm"):
        page = BeautifulSoup((out / path / "index.html").read_text(), "html.parser")
        assert [h.text for h in page.select("article h2")] == ["Dune"]
        assert [p.text for p in page.select(".synopsis")] == ["Arrakis"]
        assert page.select_one(".film-meta").text == "Engelskt tal • Svensk text"
        assert page.select_one("article .schedule-version > section:first-child time").text == "15:00"
        assert "Övriga visningar" not in (out / path / "index.md").read_text()
        assert [(h.text, h.find_next_sibling("section").time.text) for h in page.select("article h3")] == [
            ("70 mm", "18:00"),
            ("IMAX", "21:00"),
        ]
    single = BeautifulSoup((out / "stad/stockholm/aspen/index.html").read_text(), "html.parser")
    assert single.select_one("article h2").text == "Dune (IMAX)"
    assert not single.select("article h3")


def test_programme_ranks_films_by_next_day_then_number_and_proximity_of_screenings(graph, parsed, tmp_path):
    listings = {
        "Två visningar i kväll": ["01T18:00", "01T21:00"],
        "Visning i eftermiddag": ["01T14:00"],
        "Visning i kväll": ["01T09:00", "01T11:00", "01T20:00"],
        "Två visningar i morgon": ["01T10:00", "02T12:00", "02T13:00"],
        "Visningar nästa vecka": ["07T12:00", "07T14:00", "07T16:00"],
        "Redan visad": ["01T09:00", "01T11:00"],
    }
    films = {
        str(i): ({"name": name}, [("Bio Rio", f"2026-12-{start}:00+01:00") for start in starts])
        for i, (name, starts) in enumerate(listings.items())
    }
    merged = merge_datasets(graph, None, [parsed(graph, "x", ["Bio Rio"], films)], DAY)
    out = tmp_path / "www"
    sd = site_data(graph, merged, out, today=DAY)
    sd.generated_at = datetime(2026, 12, 1, 12, tzinfo=pages.SWEDEN_TZ)

    pages.build(sd)

    for path in ("stad/stockholm/index.html", "stad/stockholm/bio-rio/index.html"):
        programme = BeautifulSoup((out / path).read_text(), "html.parser")
        assert [title.get_text() for title in programme.select(".schedule-film h2")] == list(listings)


def test_banners_and_placeholders_are_no_posters(graph):
    from allabiografer.posters import poster as _poster

    def stored(size):
        buffer = io.BytesIO()
        Image.new("RGB", size, "gray").save(buffer, "PNG")
        return graph.ref(graph.put_bytes(buffer.getvalue(), "image/png", name="image.png"))

    film = graph.path("Movie", "x")
    assert _poster(graph, film, stored((500, 750)), None, {}) is not None
    # A 16:9 still, a square cover and a 150x90 "Bild saknas" placeholder.
    for size in ((1920, 1080), (1080, 1080), (150, 90)):
        assert _poster(graph, film, stored(size), None, {}) is None


def test_renamed_cinemas_redirect_from_their_former_pages(graph, parsed, tmp_path):
    listed = {"a": ({"name": "Dune"}, [("Göteborg Hagabion", "2026-12-02T18:00:00+01:00")])}
    merged = merge_datasets(graph, None, [parsed(graph, "x", ["Göteborg Hagabion"], listed)], DAY)
    out = tmp_path / "www"

    render(graph, merged, out, today=DAY)

    assert (out / "stad" / "göteborg" / "hagabion" / "index.html").is_file()
    redirect = (out / "stad" / "göteborg" / "göteborg-hagabion" / "index.html").read_text()
    target = "/stad/g%C3%B6teborg/hagabion/"
    assert '<meta charset="utf-8">' in redirect
    assert f'<meta http-equiv="refresh" content="0; url={target}">' in redirect
    assert f'<link rel="canonical" href="https://allabiografer.se{target}">' in redirect
    assert '<meta name="robots" content="noindex, follow">' in redirect
    assert f'<a href="{target}">allabiografer.se/stad/göteborg/hagabion/</a>' in redirect
    assert not (out / "film-redirects.map").exists()


def test_every_published_page_keeps_resolving(graph, parsed, tmp_path):
    from urllib.parse import unquote

    from allabiografer.render import published

    listed = {"a": ({"name": "Dune", "genre": ["Drama"]}, [("Bio Rio", "2026-12-02T18:00:00+01:00")])}
    merged = merge_datasets(graph, None, [parsed(graph, "x", ["Bio Rio"], listed)], DAY)
    pages = published(graph, render(graph, merged, tmp_path / "www", today=DAY))
    assert {"/film/dune/", "/stad/stockholm/film/dune/", "/stad/stockholm/genre/drama/"} <= pages

    # Bio Rio shows another film now, and Dune moves to Göteborg.
    elsewhere = {
        "a": ({"name": "Dune", "genre": ["Drama"]}, [("Göteborg Hagabion", "2026-12-03T18:00:00+01:00")]),
        "b": ({"name": "Heat"}, [("Bio Rio", "2026-12-03T18:00:00+01:00")]),
    }
    merged = merge_datasets(graph, merged, [parsed(graph, "x", ["Bio Rio", "Göteborg Hagabion"], elsewhere)], DAY)
    # Pages the site published before the ledger began.
    earlier = sorted(pages | {"/stad/stockholm/genre/sci-fi/", "/festival/", "/stad/stockholm/gone-bio/"})
    before = graph.put_dataset(
        {"name": "Published pages"},
        [
            {"@id": f"#p{i}", "@type": "WebPage", "url": "https://allabiografer.se" + path}
            for i, path in enumerate(earlier)
        ],
    )
    out = tmp_path / "www2"
    second = render(graph, merged, out, previous=before, today=DAY)

    def target(path):
        page = (out / path.strip("/") / "index.html").read_text()
        assert 'http-equiv="refresh"' in page, f"{path} is a page, not a redirect"
        return unquote(page.split('http-equiv="refresh" content="0; url=')[1].split('"')[0])

    # Each former page leads to its nearest one, and stays in the ledger.
    assert target("/stad/stockholm/film/dune/") == "/film/dune/"
    assert target("/stad/stockholm/genre/drama/") == "/stad/stockholm/"
    assert target("/stad/stockholm/genre/sci-fi/") == "/stad/stockholm/"
    assert target("/stad/stockholm/gone-bio/") == "/stad/stockholm/"
    assert target("/festival/") == "/"
    assert set(earlier) <= published(graph, second)


def test_a_reconciled_city_film_alias_survives_the_end_of_screenings(graph, parsed, tmp_path):
    plot = "En polis jagar en bankrånare genom Los Angeles medan båda försöker hålla ihop sina liv. " * 3
    show = ("Aspen", "2026-12-05T18:00:00+01:00")
    rio = parsed(graph, "a", ["Bio Rio"], {"1": ({"name": "Heat", "description": plot}, [])})
    aspen = parsed(graph, "b", ["Aspen"], {"2": ({"name": "Heta nätter"}, [show])})
    first = merge_datasets(graph, None, [rio], DAY)
    second = merge_datasets(graph, first, [aspen], date(2026, 12, 2))
    aspen = parsed(graph, "b", ["Aspen"], {"2": ({"name": "Heta nätter", "description": plot}, [show])})
    joined = merge_datasets(graph, second, [aspen], date(2026, 12, 3))

    alias = "stad/stockholm/film/heta-nätter/index.html"
    showing = tmp_path / "showing"
    previous = render(graph, joined, showing, today=date(2026, 12, 3))
    assert 'http-equiv="refresh" content="0; url=/stad/stockholm/film/heat/"' in (showing / alias).read_text()

    finished = tmp_path / "finished"
    render(graph, joined, finished, previous=previous, today=date(2026, 12, 6))
    assert 'http-equiv="refresh" content="0; url=/film/heat/"' in (finished / alias).read_text()


def test_the_site_check_finds_what_would_break(graph, parsed, tmp_path):
    from allabiografer.render import published
    from allabiografer.sitecheck import problems

    listed = {"a": ({"name": "Dune"}, [("Bio Rio", "2026-12-02T18:00:00+01:00")])}
    merged = merge_datasets(graph, None, [parsed(graph, "x", ["Bio Rio"], listed)], DAY)
    out = tmp_path / "www"
    paths = published(graph, render(graph, merged, out, today=DAY))
    assert problems(out, paths) == []

    (out / "film" / "dune" / "index.html").unlink()
    (out / "stad" / "stockholm" / "film" / "dune" / "index.html").unlink()
    found = problems(out, paths | {"/stad/gone/"})
    assert "published page missing: /film/dune/" in found
    assert "published page missing: /stad/gone/" in found
    assert "broken link: /stad/stockholm/film/dune/" in found
    assert any(problem.startswith("sitemap lists no page") for problem in found)


def test_a_render_keeps_the_images_still_used_and_deletes_the_rest(graph, parsed, tmp_path):
    buffer = io.BytesIO()
    Image.new("RGB", (1000, 1500), "teal").save(buffer, "PNG")
    poster = graph.put_bytes(buffer.getvalue(), "image/png", name="poster.png")
    listed = {"a": ({"name": "Dune", "image": graph.ref(poster)}, [("Bio Rio", "2026-12-02T18:00:00+01:00")])}
    merged = merge_datasets(graph, None, [parsed(graph, "x", ["Bio Rio"], listed)], DAY)
    out = tmp_path / "www"
    render(graph, merged, out, today=DAY)
    images = {path: path.stat().st_mtime_ns for name in ("og", "posters") for path in (out / name).iterdir()}
    # Every page of a city shares its card; every page of a film shares the film's.
    assert len(list((out / "og").iterdir())) == 3  # Site, Stockholm, Dune.
    stale = out / "og" / "stale.jpg"
    stale.write_bytes(b"")

    render(graph, merged, out, today=DAY)

    assert {path: path.stat().st_mtime_ns for path in images} == images
    assert not stale.exists()
