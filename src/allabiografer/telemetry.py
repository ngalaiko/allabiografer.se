"""OTLP spans for a build invocation, independent of the stored provenance graph."""

import os
from contextlib import contextmanager
from contextvars import ContextVar

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import StatusCode, Tracer

_tracer = ContextVar[Tracer | None]("build_tracer", default=None)


@contextmanager
def span(name: str, **attributes: str | bool | int):
    tracer = _tracer.get()
    if tracer is None:
        yield
        return

    # Adapter errors can include URLs or response contents; export only the type.
    with tracer.start_as_current_span(
        name, attributes=attributes, record_exception=False, set_status_on_exception=False
    ) as current:
        try:
            yield
        except BaseException as error:
            current.set_attribute("error.type", type(error).__name__)
            current.set_status(StatusCode.ERROR)
            raise


@contextmanager
def build_trace(mode: str, *, production: bool):
    if not os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
        yield
        return

    provider = TracerProvider(
        sampler=ALWAYS_ON,
        resource=Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME") or "allabiografer-build"}),
        shutdown_on_exit=False,
    )
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    token = _tracer.set(provider.get_tracer(__name__))
    try:
        github = {
            attribute: value
            for attribute, variable in (("ci.run.id", "GITHUB_RUN_ID"), ("ci.run.attempt", "GITHUB_RUN_ATTEMPT"))
            if (value := os.getenv(variable))
        }
        name = {
            "update": "Update programme data",
            "render": "Render site",
            "update-and-render": "Update and render",
        }[mode]
        with span(name, **{"build.mode": mode, "build.production": production}, **github):
            yield
    finally:
        _tracer.reset(token)
        # The process is short-lived; send pending spans even when the build fails.
        provider.shutdown()
