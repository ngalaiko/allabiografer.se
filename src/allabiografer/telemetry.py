"""OTLP telemetry for a build invocation, independent of the stored provenance graph."""

import os
from contextlib import ExitStack, contextmanager, nullcontext
from contextvars import ContextVar
from time import time_ns

from opentelemetry._logs import Logger, SeverityNumber
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import StatusCode, Tracer

_tracer = ContextVar[Tracer | None]("build_tracer", default=None)
_logger = ContextVar[Logger | None]("build_logger", default=None)


def build_log(message: str, *, severity: SeverityNumber = SeverityNumber.INFO, **attributes: str | bool | int):
    # Export only explicit diagnostic events, never console output or third-party logger records.
    if (logger := _logger.get()) is not None:
        logger.emit(
            timestamp=time_ns(),
            body=message,
            severity_number=severity,
            severity_text=severity.name,
            attributes=attributes,
        )


@contextmanager
def span(name: str, **attributes: str | bool | int):
    tracer = _tracer.get()
    # Adapter errors can include URLs or response contents; export only the type.
    with (
        tracer.start_as_current_span(name, attributes=attributes, record_exception=False, set_status_on_exception=False)
        if tracer is not None
        else nullcontext()
    ) as current:
        try:
            yield
        except BaseException as error:
            error_type = type(error).__name__
            if current is not None:
                current.set_attribute("error.type", error_type)
                current.set_status(StatusCode.ERROR)
            build_log(
                "Build step failed",
                severity=SeverityNumber.ERROR,
                **{"build.step": name, "error.type": error_type},
                **attributes,
            )
            raise


@contextmanager
def build_trace(mode: str, *, production: bool):
    traces = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    logs = os.getenv("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT")
    if not (traces or logs):
        yield
        return

    attributes = {"build.mode": mode, "build.production": production}
    for attribute, variable in (("ci.run.id", "GITHUB_RUN_ID"), ("ci.run.attempt", "GITHUB_RUN_ATTEMPT")):
        if value := os.getenv(variable):
            attributes[attribute] = value
    service = {"service.name": os.getenv("OTEL_SERVICE_NAME") or "allabiografer-build"}
    name = {
        "update": "Update programme data",
        "render": "Render site",
        "update-and-render": "Update and render",
    }[mode]
    # Both providers flush after the root span closes, including on failed CLI runs.
    with ExitStack() as cleanup:
        if traces:
            tracer_provider = TracerProvider(
                sampler=ALWAYS_ON, resource=Resource.create(service), shutdown_on_exit=False
            )
            cleanup.callback(tracer_provider.shutdown)
            tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
            cleanup.callback(_tracer.reset, _tracer.set(tracer_provider.get_tracer(__name__)))
        if logs:
            logger_provider = LoggerProvider(resource=Resource.create(service | attributes), shutdown_on_exit=False)
            cleanup.callback(logger_provider.shutdown)
            logger_provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
            cleanup.callback(_logger.reset, _logger.set(logger_provider.get_logger(__name__)))
        with span(name, **attributes):
            build_log("Build started")
            yield
            build_log("Build completed")
