import json
import os
import re
import subprocess
import sys
from contextlib import nullcontext
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import pytest
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from allabiografer import _capture, pipeline
from allabiografer.graph import Graph
from allabiografer.merge import merge_datasets
from allabiografer.model import AudioFormat, Presentation, VideoFormat
from allabiografer.model.version import AudioVersion, ContentVersion, Language, SubtitleVersion
from allabiografer.parsing import screening_fields
from allabiografer.schedule import feeds


def test_assets_are_compressed_when_worthwhile_and_addressed_by_ni(tmp_path):
    graph = Graph(tmp_path)
    page = graph.read(graph.put_bytes(b"<p>bio</p>" * 200, "text/html", name="page.html", url="https://example.org"))
    image = graph.read(graph.put_bytes(bytes(range(256)), "image/jpeg", name="poster.jpg"))

    assert page["@type"] == "DataDownload"
    assert page["encodingFormat"] == "text/html+zstd"
    assert page["contentUrl"].startswith("ni:///sha-256;")
    assert (tmp_path / "assets" / page["sha256"]).stat().st_size == int(page["contentSize"])
    assert graph.content(page) == b"<p>bio</p>" * 200
    assert image["@type"] == "ImageObject"
    assert image["encodingFormat"] == "image/jpeg"
    assert graph.content(image) == bytes(range(256))


def test_entities_are_named_by_content(tmp_path):
    graph = Graph(tmp_path)
    first = graph.put("Thing", {"name": "x"})
    assert graph.put("Thing", {"name": "x"}) == first
    assert graph.put("Thing", {"name": "y"}) != first


def test_screening_fields_use_bcp47_tags_and_video_formats_only():
    version = ContentVersion(AudioVersion(languages=frozenset({Language.ENGLISH})), SubtitleVersion(frozenset()))
    presentation = Presentation(
        video=frozenset({VideoFormat.MM_70, VideoFormat.IMAX, VideoFormat.THREE_D}),
        audio=frozenset({AudioFormat.DOLBY_ATMOS}),
    )

    assert screening_fields(version, presentation) == {
        "inLanguage": ["en"],
        "subtitleLanguage": [],
        "videoFormat": ["3D", "IMAX", "Dolby Atmos", "70 mm"],
    }
    assert screening_fields(ContentVersion(), Presentation()) == {}


def test_screening_formats_are_read_from_labels_and_fill_unstated_aspects():
    from allabiografer.normalize import screening_facts

    found = screening_facts(format="2D 3D IMAX Laser Atmos 35mm 70 mm D-Box iSense Infinity Vision 4K XL")
    assert found["presentation"] == Presentation(
        video=frozenset(VideoFormat)
        - {VideoFormat.TWO_D, VideoFormat.MM_35, VideoFormat.DOLBY_CINEMA, VideoFormat.FOUR_DX, VideoFormat.SCREENX},
        audio=frozenset({AudioFormat.DOLBY_ATMOS}),
    )
    found = screening_facts(format="IMAX", source_texts=("ScreenX 3D Atmos",))
    assert found["presentation"] == Presentation(
        video=frozenset({VideoFormat.IMAX, VideoFormat.THREE_D}), audio=frozenset({AudioFormat.DOLBY_ATMOS})
    )


@pytest.fixture
def otlp_receiver():
    traces, logs = [], []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            requests, message = (
                (logs, ExportLogsServiceRequest) if self.path.endswith("/logs") else (traces, ExportTraceServiceRequest)
            )
            requests.append((self.path, self.headers.get("Authorization"), message.FromString(body)))
            self.send_response(200)
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Receiver) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/i/v1", traces, logs
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture
def otlp_requests(monkeypatch, otlp_receiver):
    endpoint, traces, _ = otlp_receiver
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", f"{endpoint}/traces")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_HEADERS", "Authorization=Bearer test-token")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER", "always_off")
    return traces


@pytest.fixture
def otlp_logs(monkeypatch, otlp_receiver):
    endpoint, _, logs = otlp_receiver
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", f"{endpoint}/logs")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_LOGS_HEADERS", "Authorization=Bearer test-token")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "allabiografer-build")
    monkeypatch.setenv("TANGLED_PIPELINE_ID", "12345")
    return logs


def test_run_records_actions_and_links_screenings_to_the_registry(graph, monkeypatch, otlp_requests, otlp_logs):
    feed = feeds(graph.root)["Ale Medborgarhusets Bio"]
    cinemas = {"cinemas": [{"id": 16484}]}
    programme = {"movies": []}

    def fetch_pages(session, inputs, today, *, selectors=None):
        assert selectors == {"16484"}
        (inputs / "programme-16484.json").write_text(json.dumps(programme))
        (inputs / "cinemas.json").write_text(json.dumps(cinemas))

    def rows(inputs, today):
        assert json.loads((inputs / "cinemas.json").read_text()) == cinemas
        version = ContentVersion(AudioVersion(languages=frozenset({Language.SWEDISH})))
        start = datetime(2026, 12, 1, 18, tzinfo=UTC)
        yield (
            ("16484",),
            "1",
            start,
            "https://bio.se",
            version,
            Presentation(),
            "m",
            "cinemas.json",
            {"name": "Film"},
            "programme-16484.json",
        )
        yield (
            ("99",),
            "2",
            start,
            "https://bio.se",
            version,
            Presentation(),
            "m",
            "cinemas.json",
            {"name": "Film"},
            "cinemas.json",
        )

    modules = {
        "fetch": SimpleNamespace(fetch_pages=fetch_pages),
        "parse": SimpleNamespace(rows=rows),
        "bio_se": SimpleNamespace(SITE="bio.se"),
    }
    monkeypatch.setattr(_capture, "import_module", lambda name, package: modules[name.rsplit(".", 1)[1]])
    monkeypatch.setattr("allabiografer.parsing.import_module", lambda name, package: modules[name.rsplit(".", 1)[1]])
    monkeypatch.setattr(pipeline._http, "session", lambda: nullcontext(SimpleNamespace(headers={})))
    monkeypatch.setattr(pipeline, "datetime", SimpleNamespace(now=lambda tz: datetime(2026, 11, 26, tzinfo=tz)))

    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "token")
    tmdb_response = SimpleNamespace(status_code=200, content=b"{}", raise_for_status=lambda: None)
    tmdb_session = SimpleNamespace(get=lambda address, headers=None, timeout=None: tmdb_response)
    monkeypatch.setattr(pipeline.tmdb, "recording", lambda graph, session: pipeline.tmdb.Answers(graph, tmdb_session))

    monkeypatch.setattr(
        sys, "argv", ["allabiografer", "--no-render", "--data", str(graph.root), "--cinema", feed.cinema]
    )
    pipeline.main()
    result = pipeline.latest(graph)
    assert result is not None

    spans = {}
    for path, authorization, request in otlp_requests:
        assert path == "/i/v1/traces"
        assert authorization == "Bearer test-token"
        for resource in request.resource_spans:
            for scope in resource.scope_spans:
                spans.update((span.name, span) for span in scope.spans)
    root = spans["Update programme data"]
    update = spans["Update programme"]
    assert root.parent_span_id == b""
    assert update.parent_span_id == root.span_id
    for name in ("Download bio.se", "Read bio.se", "Look up films on TMDB", "Build programme"):
        assert spans[name].trace_id == root.trace_id
        assert spans[name].parent_span_id == update.span_id
    prune = spans["Prune old runs"]
    for name in ("Inventory stored runs and media", "Find objects to retain", "Delete unretained objects"):
        assert spans[name].parent_span_id == prune.span_id

    logs = {}
    for path, authorization, request in otlp_logs:
        assert (path, authorization) == ("/i/v1/logs", "Bearer test-token")
        for resource in request.resource_logs:
            fields = {attr.key: attr.value.string_value for attr in resource.resource.attributes}
            assert fields["service.name"] == "allabiografer-build"
            assert fields["build.mode"] == "update"
            assert fields["ci.run.id"] == "12345"
            for scope in resource.scope_logs:
                logs.update((log.body.string_value, log) for log in scope.log_records)
    download = logs["Source downloads captured"]
    assert (download.trace_id, download.span_id) == (root.trace_id, spans["Download bio.se"].span_id)
    assert {attr.key: attr.value.int_value for attr in download.attributes}["source.download.count"] == 2
    assert logs["Pruning completed"].span_id == prune.span_id
    assert logs["Build completed"].span_id == root.span_id

    actions = [
        graph.read(path) for kind in ("DownloadAction", "CreateAction") for path in graph.schema.glob(f"{kind}/*")
    ]
    assert sorted(action["name"] for action in actions) == [
        "Build programme",
        "Download bio.se",
        "Look up films on TMDB",
        "Read bio.se",
    ]
    assert {action["actionStatus"] for action in actions} == {"https://schema.org/CompletedActionStatus"}
    for action_path in graph.schema.glob("*Action/*"):
        module = graph.read(graph.resolve(action_path, graph.read(action_path)["instrument"]))
        assert graph.read(graph.resolve(action_path, module["isPartOf"]))["@type"] == "SoftwareSourceCode"
    merged = graph.read(result)
    assert merged["temporalCoverage"] == date(2026, 11, 26).isoformat()
    screenings = [part for part in graph.parts(result).values() if part["@type"] == "ScreeningEvent"]
    assert len(screenings) == 1
    assert screenings[0]["inLanguage"] == ["sv"]
    assert graph.resolve(result, screenings[0]["location"]) == graph.path("MovieTheater", feed.cinema).resolve()

    # The result alone leads to each part's sources: parsed parts, then the captured files.
    def captured(origin, reference):
        dataset, part = graph.find(origin, reference)
        links = part["isBasedOn"] if isinstance(part["isBasedOn"], list) else [part["isBasedOn"]]
        return [graph.read(graph.resolve(dataset, link))["name"] for link in links]

    assert captured(result, screenings[0]["isBasedOn"]) == ["programme-16484.json"]
    (film,) = [part for part in graph.parts(result).values() if part["@type"] == "Movie"]
    records = [link for link in film["isBasedOn"] if "#" in link["@id"]]
    assert [name for link in records for name in captured(result, link)] == ["cinemas.json"]
    # The TMDB responses looked up for it.
    responses = [graph.read(graph.resolve(result, link)) for link in film["isBasedOn"] if "#" not in link["@id"]]
    assert responses
    assert all(response["isBasedOn"].startswith("https://api.themoviedb.org/3/") for response in responses)
    # The run's result is what its last step produced, and that step names every input.
    (built,) = [
        action
        for action in actions
        if action.get("result") and graph.resolve(graph.path("CreateAction", "_"), action["result"]) == result
    ]
    assert built["name"] == "Build programme"
    inputs = {graph.read(graph.resolve(graph.path("CreateAction", "_"), link))["name"] for link in built["object"]}
    assert inputs == {"bio.se listings", "TMDB answers"}


def test_render_telemetry(graph, parsed, monkeypatch, otlp_requests, otlp_logs):
    source = parsed(graph, "x", ["Bio Rio"], {"a": ({"name": "Dune"}, [("Bio Rio", "2026-12-02T18:00:00+01:00")])})
    programme = merge_datasets(graph, None, [source], date(2026, 12, 1))
    with pipeline.action(graph, "UpdateAction", {"name": "Update programme"}) as outcome:
        outcome["result"] = graph.ref(programme)

    monkeypatch.setattr(sys, "argv", ["allabiografer", "--render-only", "--data", str(graph.root)])
    pipeline.main()

    spans = {
        span.name: span
        for _, _, request in otlp_requests
        for resource in request.resource_spans
        for scope in resource.scope_spans
        for span in scope.spans
    }
    root = spans["Render site"]
    for name in ("Find latest programme", "Find previously published pages", "Render allabiografer.se"):
        assert spans[name].parent_span_id == root.span_id
    (rendered,) = [
        log
        for _, _, request in otlp_logs
        for resource in request.resource_logs
        for scope in resource.scope_logs
        for log in scope.log_records
        if log.body.string_value == "Site pages rendered"
    ]
    assert (rendered.trace_id, rendered.span_id) == (root.trace_id, spans["Render allabiografer.se"].span_id)
    assert (graph.root / "www" / "index.html").is_file()


def test_source_snapshot_is_deterministic_and_restorable(tmp_path):
    import io
    import tarfile

    from allabiografer.code import ROOT, archive, source_code

    assert archive() == archive()
    graph = Graph(tmp_path)
    code = graph.read(source_code(graph))
    assert code["version"].removesuffix("-dirty").isalnum()
    snapshot = graph.read(graph.resolve(graph.path("SoftwareSourceCode", "_"), code["encoding"]))
    with tarfile.open(fileobj=io.BytesIO(graph.content(snapshot))) as tar:
        pipeline_file = tar.extractfile("src/allabiografer/pipeline.py").read()
        names = tar.getnames()
    assert pipeline_file == (ROOT / "src" / "allabiografer" / "pipeline.py").read_bytes()
    assert "uv.lock" in names
    assert "data/allabiografer/schema/MovieTheater/Bio Rio.jsonld" in names
    assert not any(name.startswith(("src/parse", "src/store", "tests")) for name in names)


def test_single_cinema_adapters_reject_other_selections():
    from allabiografer.sources._shared import single

    single(None)
    single({None})
    with pytest.raises(ValueError, match="Single-cinema"):
        single({"other"})


def test_failed_adapter_is_recorded_and_others_still_merge(graph, monkeypatch):

    def fetch(graph, adapter, group, day, *, deadline):
        raise ValueError("source changed")

    monkeypatch.setattr(pipeline, "fetch", fetch)
    with pytest.raises(RuntimeError, match="Every adapter failed"):
        pipeline.run(graph, [feeds(graph.root)["Ale Medborgarhusets Bio"]], previous=None)


def test_budgeted_capture_starts_only_while_time_remains(tmp_path):
    # No selected Bioguiden venues means the child makes no requests.
    args = ("bioguiden_se", tmp_path, date(2026, 12, 1), set())
    assert _capture.download(*args, deadline=pipeline.monotonic() + 30) == {}
    with pytest.raises(TimeoutError, match="before starting"):
        _capture.download(*args, deadline=pipeline.monotonic() - 1)


def test_source_budget_discards_partial_download_and_keeps_screenings(graph, parsed, monkeypatch):
    feed = feeds(graph.root)["Bio Rio"]
    start = "2026-12-02T18:00:00+01:00"
    source = parsed(graph, feed.adapter, [feed.name], {"a": ({"name": "Dune"}, [(feed.name, start)])})
    previous = merge_datasets(graph, None, [source], date(2026, 12, 1))
    orphan = graph.put("Dataset", {"name": "old"})

    def stalled(command, *, timeout):
        assert 0 < timeout <= 60
        (Path(command[4]) / "partial.html").write_text("partial")
        raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(pipeline, "datetime", SimpleNamespace(now=lambda tz: datetime(2026, 12, 1, tzinfo=tz)))
    monkeypatch.setattr(subprocess, "check_output", stalled)
    monkeypatch.setattr(pipeline, "fetch_tmdb", lambda *args: None)
    result, failures = pipeline.run(graph, [feed], previous=previous, source_budget=60)

    assert failures == {feed.adapter: "TimeoutError: Source download budget exhausted"}
    assert pipeline.latest(graph) == result
    assert [part["startDate"] for part in graph.parts(result).values() if part["@type"] == "ScreeningEvent"] == [start]
    (download,) = graph.entities("DownloadAction")
    assert graph.read(download)["actionStatus"] == "https://schema.org/FailedActionStatus"
    assert not any(graph.read(path)["name"] == "partial.html" for path in graph.entities("DataDownload"))
    assert pipeline.prune(graph) == (0, 0)
    assert graph.exists(orphan)


def test_no_prune_defers_cleanup_until_separate_command(graph, monkeypatch):
    from allabiografer import prune

    orphan = graph.put("Dataset", {"name": "old"})
    programme = graph.put_dataset({"name": "new"}, [])

    def update(graph, selected, *, previous, source_budget):
        assert source_budget == 600
        with pipeline.action(graph, "UpdateAction", {"name": "Update programme"}) as outcome:
            outcome["result"] = graph.ref(programme)
        return programme, {}

    monkeypatch.setattr(pipeline, "run", update)
    args = ["--data", str(graph.root)]
    monkeypatch.setattr(sys, "argv", ["allabiografer", *args, "--no-render", "--no-prune", "--source-budget", "600"])
    pipeline.main()
    assert graph.exists(orphan)
    monkeypatch.setattr(sys, "argv", ["allabiografer-prune", *args])
    prune.main()
    assert not graph.exists(orphan)
    assert graph.exists(programme)


def test_failed_build_flushes_safe_diagnostics_without_tracing(graph, monkeypatch, otlp_logs, capsys):
    def fetch(graph, adapter, group, day, *, deadline):
        raise ValueError("https://example.org/?token=private-source-detail")

    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    monkeypatch.setattr(pipeline, "fetch", fetch)
    feed = feeds(graph.root)["Ale Medborgarhusets Bio"]
    monkeypatch.setattr(
        sys, "argv", ["allabiografer", "--no-render", "--data", str(graph.root), "--cinema", feed.cinema]
    )
    with pytest.raises(RuntimeError, match="Every adapter failed"):
        pipeline.main()

    records = [
        log
        for _, _, request in otlp_logs
        for resource in request.resource_logs
        for scope in resource.scope_logs
        for log in scope.log_records
    ]
    warning = next(log for log in records if log.body.string_value == "Source update failed; no new snapshot used")
    assert warning.severity_text == "WARN"
    assert not warning.trace_id
    assert {attr.key: attr.value.string_value for attr in warning.attributes} == {
        "source.adapter": feed.adapter,
        "source.phase": "download",
        "error.type": "ValueError",
    }
    assert records[-1].severity_text == "ERROR"
    assert records[-1].body.string_value == "Build step failed"
    assert all(log.body.string_value != "Build completed" for log in records)
    assert all(b"private-source-detail" not in request.SerializeToString() for _, _, request in otlp_logs)
    assert "private-source-detail" in capsys.readouterr().err


def test_every_adapter_names_its_website():
    from allabiografer.parsing import site
    from allabiografer.schedule import feeds

    adapters = {feed.adapter for feed in feeds().values()}
    assert all(re.fullmatch(r"[a-z0-9.-]+\.[a-z]+", site(adapter)) for adapter in adapters)


def test_trace_draws_a_run_its_steps_and_a_films_sources(graph, parsed):
    from allabiografer import trace
    from allabiografer.merge import merge_datasets
    from allabiografer.pipeline import action

    listed = {"a": ({"name": "Dune"}, [("Bio Rio", "2026-12-02T18:00:00+01:00")])}
    with action(graph, "UpdateAction", {"name": "Update programme"}) as run:
        source = parsed(graph, "x", ["Bio Rio"], listed)
        with action(graph, "CreateAction", {"name": "Read x", "object": graph.ref(source)}) as read:
            read["result"] = graph.ref(source)
        with action(graph, "CreateAction", {"name": "Build programme", "object": [graph.ref(source)]}) as build:
            programme = merge_datasets(graph, None, [source], date(2026, 12, 1))
            build["result"] = run["result"] = graph.ref(programme)
    (path,) = graph.entities("UpdateAction")

    overview = trace.overview(graph, path).source()
    assert "Build programme" in overview
    assert "1 Movie, 1 ScreeningEvent" in overview
    assert "Bio Rio<br/>1 screenings" in trace.step(graph, path, "Read x").source()
    assert "read as" in trace.film(graph, programme, "dune").source()


@pytest.mark.skipif(not os.environ.get("PELE"), reason="Pele comes from the Nix shell")
def test_trace_renders_svg_with_pele():
    from allabiografer import trace

    assert trace.svg("flowchart LR\n  a --> b\n").startswith("<svg")
