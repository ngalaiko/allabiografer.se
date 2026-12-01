"""One-time, locked publication of four source-backed national film pages."""

import base64
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from allabiografer.graph import DATA, Graph
from allabiografer.merge import build
from allabiografer.pipeline import COMPLETED, latest, published, timestamp
from allabiografer.render import FILM, render
from allabiografer.render import published as page_paths
from allabiografer.sitecheck import _file, _redirect, problems
from allabiografer.sources._shared import STOCKHOLM
from allabiografer.store import BucketStore, LocalStore

ACTION = "seo-four-film-backfill-20261201"
RECORDS = "cdcf873b47a39bcd0f16115bdc1065005e985634f23f9923b3c50b87a6bec604"
SEED = "a829e05b7627eb9f746e5e88e80bb67247cfb8aa8f960ff5a22655a44797be10"
SLUGS = {
    "rammstein-live-in-mexico-city": (1753205, 3, 27),
    "stray-kids-world-tour-run-it-live-viewing": (1795555, 1, 38),
    "lalka": (1321666, 1, 83),
    "sofijah": (1724818, 1, 2),
}
TARGETS = {f"/film/{slug}/" for slug in SLUGS}
ARCHIVE_SHA = "ee6879a0fd0408cd150bc73690c87b9e7892b76711b228e7338786f03a06e8f0"


class StagedStore:
    """Read from the locked baseline; stage every write on disk. No production deletes."""

    def __init__(self, remote, local):
        self.remote = remote
        self.local = local
        prefix = ("schema/UpdateAction/", "schema/CreateAction/")
        keys = sorted({key for p in prefix for key in remote.list(p)})
        self.actions = dict(zip(keys, remote.get_many(keys), strict=True))

    def get(self, key):
        if self.local.exists(key):
            return self.local.get(key)
        if key in self.actions:
            return self.actions[key]
        return self.remote.get(key)

    def exists(self, key):
        return self.local.exists(key) or self.remote.exists(key)

    def list(self, prefix):
        return iter(sorted(set(self.local.list(prefix)) | set(self.remote.list(prefix))))

    def prefetch(self, keys):
        self.remote.prefetch(sorted({k for k in keys if k not in self.actions and not self.local.exists(k)}))

    def put(self, key, data):
        self.local.put(key, data)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def fields(graph, path):
    return {
        key: value for key, value in graph.read(path).items() if key not in ("@context", "@id", "@type", "distribution")
    }


def archive(graph, day):
    records = graph.path("Dataset", RECORDS)
    seed = graph.path("Dataset", SEED)
    bundle = json.loads(Path(__file__).with_name("archive-graph.json").read_text())
    for key, encoded in bundle.items():
        require(
            re.fullmatch(r"(?:assets/[0-9a-f]{64}|schema/(?:Dataset|DataDownload)/[0-9a-f]{64}\.jsonld)", key),
            "Archive bundle contains an unexpected key",
        )
        graph.store.put(key, base64.b64decode(encoded, validate=True))
    movies = list(reversed(list(graph.parts(seed).values())))
    identified = {}
    for movie in movies:
        slug = movie["identifier"][0]["value"]
        require(slug in SLUGS and slug not in identified and movie["@type"] == "Movie", "Unexpected archive film")
        tmdb, count, shows = SLUGS[slug]
        links = movie["isBasedOn"]
        require(len(links) == count, f"Wrong source count for {slug}")
        evidence = set()
        for link in links:
            dataset, part = graph.find(seed, link)
            require(dataset == records and part["@type"] == "Movie", f"Wrong source part for {slug}")
            require(part["sameAs"] == [f"https://www.themoviedb.org/movie/{tmdb}"], f"Wrong source identity for {slug}")
            evidence.add(graph.resolve(records, part["isBasedOn"]))
        require(len(evidence) == 1, f"Wrong evidence links for {slug}")
        path = evidence.pop()
        source = json.loads(graph.content(graph.read(path)))
        require(
            source["archive_sha256"] == ARCHIVE_SHA
            and source["movie"]["tmdb_id"] == tmdb
            and len(source["films"]) == count
            and len(source["historical_screenings"]) == shows
            and all(row["date"] < day.isoformat() for row in source["historical_screenings"]),
            f"Archive evidence does not match {slug}",
        )
        identified[slug] = (movie["@id"].removeprefix("#"), path)
    require(identified.keys() == SLUGS.keys(), "Archive must contain exactly the four requested films")
    return seed, records, movies, identified


def inspect_render(graph, programme, ledger, out, day):
    result = render(graph, programme, out, previous=ledger, today=day)
    published_paths = page_paths(graph, result)
    failures = problems(out, published_paths)
    require(not failures, f"sitecheck failed: {failures[:8]}")
    canonical = {urlsplit(node.text).path for node in ET.parse(out / "sitemap.xml").findall(".//{*}loc")}
    redirects = {path: _redirect(_file(out, path)) for path in published_paths - canonical}
    return canonical, published_paths, redirects


def verify_targets(out, canonical):
    require(canonical >= TARGETS, "Restored national URLs must all be in the sitemap")
    for path in sorted(TARGETS):
        text = _file(out, path).read_text()
        require(
            "Inga kommande visningar publicerade." in text
            and f'<link rel="canonical" href="https://allabiografer.se{path}">' in text,
            f"Unexpected rendered target: {path}",
        )


def backfill(remote, root):
    stage = LocalStore(root / "stage")
    graph = Graph(DATA, StagedStore(remote, stage))
    day = datetime.now(STOCKHOLM).date()
    before, ledger = latest(graph), published(graph)
    require(before is not None and ledger is not None, "Production Programme or published ledger is missing")
    print(f"Locked production Programme={before.stem} ledger={ledger.stem}", flush=True)
    marker = graph.path("UpdateAction", ACTION)
    if graph.exists(marker):
        record = graph.read(marker)
        require(
            record["actionStatus"] == COMPLETED and graph.resolve(marker, record["result"]) == before,
            "Prior backfill exists but is not the latest Programme; will not overwrite a newer run",
        )
        out = root / "retry"
        canonical, _, _ = inspect_render(graph, before, ledger, out, day)
        verify_targets(out, canonical)
        print("Backfill already committed; retrying release without writing another UpdateAction", flush=True)
        return

    start = timestamp()
    # Read all the same production state whether the previously rehearsed pins moved or not.
    baseline = graph.parts(before)
    graph.prefetch(
        [
            graph.resolve(before, ref)
            for part in baseline.values()
            if part["@type"] == "Movie"
            for ref in part["isBasedOn"]
            if "#" not in ref["@id"]
        ]
    )
    control, warnings = build(graph, before, [], day)
    require(not warnings and control == before, "No-backfill reconciliation changes the production Programme")
    seed, records, movies, identified = archive(graph, day)
    expected_ids = {part for part, _ in identified.values()}
    require(not expected_ids & baseline.keys(), "At least one target film already exists, without the backfill marker")
    graft = graph.put_dataset(fields(graph, before), list(reversed(list(baseline.values()))) + movies)
    candidate, warnings = build(graph, graft, [], day)
    again, repeat_warnings = build(graph, candidate, [], day)
    require(not warnings and not repeat_warnings and again == candidate, "Backfill reconciliation is not stable")
    after = graph.parts(candidate)
    require(
        fields(graph, candidate) == fields(graph, before)
        and after.keys() == baseline.keys() | expected_ids
        and all(after[key] == part for key, part in baseline.items()),
        "Candidate changes source snapshots, unrelated films, or screenings",
    )
    for slug, (part_id, evidence) in identified.items():
        film = after[part_id]
        tmdb_url = f"https://www.themoviedb.org/movie/{SLUGS[slug][0]}"
        require(
            film["@type"] == "Movie"
            and film["identifier"][0] == {"@type": "PropertyValue", "propertyID": FILM, "value": slug}
            and film["sameAs"] == [tmdb_url]
            and film["isBasedOn"] == [graph.ref(evidence)]
            and sum(tmdb_url in item.get("sameAs", []) for item in after.values()) == 1,
            f"Restored film has wrong identity or provenance: {slug}",
        )

    script = graph.put_bytes(Path(__file__).read_bytes(), "text/x-python", name="seo-backfill.py")
    instrument = graph.put(
        "SoftwareSourceCode", {"name": ".github/seo-backfill/apply.py", "encoding": graph.ref(script)}
    )
    # Render output is a gate, not a write to the production published-page ledger.
    dependencies = sorted(set(stage.list("assets")) | set(stage.list("schema")))
    base_canonical, base_published, base_redirects = inspect_render(graph, before, ledger, root / "baseline", day)
    out = root / "candidate"
    canonical, published_paths, redirects = inspect_render(graph, candidate, ledger, out, day)
    require(base_published == page_paths(graph, ledger), "Baseline render changes the locked published ledger")
    require(
        not TARGETS & base_published
        and canonical == base_canonical | TARGETS
        and published_paths == base_published | TARGETS
        and redirects == base_redirects,
        "Backfill changes URLs or redirects other than the four national film pages",
    )
    verify_targets(out, canonical)
    print(
        f"Gates passed: {len(base_canonical)} → {len(canonical)} canonical, "
        f"{len(base_published)} → {len(published_paths)} published, {len(redirects)} redirects unchanged",
        flush=True,
    )

    for key in dependencies:
        if not remote.exists(key):
            remote.put(key, stage.get(key))
    remote.flush()
    Graph(DATA, remote).save(
        "UpdateAction",
        ACTION,
        {
            "name": "Backfill four previously published film identities",
            "startTime": start,
            "endTime": timestamp(),
            "actionStatus": COMPLETED,
            "targetCollection": graph.ref(before),
            "object": [graph.ref(ledger), graph.ref(records), graph.ref(seed), graph.ref(graft)],
            "instrument": graph.ref(instrument),
            "result": graph.ref(candidate),
            "url": f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/"
            f"{os.environ.get('GITHUB_REPOSITORY', 'ngalaiko/allabiografer.se')}/actions/runs/"
            f"{os.environ.get('GITHUB_RUN_ID', '')}",
        },
    )
    print(f"Committed UpdateAction/{ACTION}; Programme={candidate.stem}; no pruning", flush=True)


if __name__ == "__main__":
    require(
        os.environ.get("R2_BUCKET") == "allabiografer-store" and os.environ.get("R2_JURISDICTION") == "eu",
        "Expected the production EU bucket",
    )
    with tempfile.TemporaryDirectory(prefix="seo-backfill-") as scratch:
        backfill(BucketStore.from_environment(cache=DATA / ".cache"), Path(scratch))
