from datetime import date

from allabiografer.sources.karlskogabio_nu.parse import rows


def test_recovers_saga_bios_mistyped_december_monday(tmp_path):
    programme = """
        <article class="post">
          <h2 class="entry-title"><a href="/film/">Film</a></h2>
          <div class="entry-excerpt">
            <p>Måndag 2026-17-07&nbsp; 17:45 &amp; 20:00</p>
            <p>Tisdag 2026-12-08 18:00</p>
            <p>Tisdag 2026-17-07 18:30</p>
            <p>Måndag 2026-17-14 19:00</p>
          </div>
        </article>
    """
    for name in ("programme.html", "monday.html", "upcoming.html"):
        (tmp_path / name).write_text(programme, encoding="utf-8")

    assert [row[2].isoformat() for row in rows(tmp_path, date(2026, 12, 4))] == [
        "2026-12-07T17:45:00+01:00",
        "2026-12-07T20:00:00+01:00",
        "2026-12-08T18:00:00+01:00",
    ]
