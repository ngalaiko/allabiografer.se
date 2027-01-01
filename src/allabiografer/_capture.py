"""Download into scratch space, isolated from the store so a timeout can stop the whole adapter."""

import json
import subprocess
import sys
from datetime import date
from importlib import import_module
from pathlib import Path
from time import monotonic

from . import session as _http


class Recorder:
    """A requests-compatible session that remembers where each capture came from."""

    def __init__(self, session):
        self.session = session
        self.headers = session.headers
        self.origins: dict[str, tuple[str, str]] = {}

    def note(self, name: str, url: str, content_type: str) -> None:
        self.origins[name] = (url, content_type)

    def get(self, url, **kwargs):
        return self.session.get(url, **kwargs)

    def post(self, url, **kwargs):
        return self.session.post(url, **kwargs)


def download(adapter: str, inputs: Path, day: date, selectors: set[str | None], deadline: float | None = None) -> dict:
    if deadline is None:
        module = import_module(f".sources.{adapter}.fetch", __package__)
        with _http.session() as client:
            recorder = Recorder(client)
            module.fetch_pages(recorder, inputs, day, selectors=selectors)
            return recorder.origins

    # Request timeouts cannot bound retries, Retry-After or an entire sequence of pages.
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("Source download budget exhausted before starting")
    command = [sys.executable, "-m", __name__, adapter, str(inputs), day.isoformat(), json.dumps(list(selectors))]
    try:
        return json.loads(subprocess.check_output(command, timeout=remaining))
    except subprocess.TimeoutExpired:
        raise TimeoutError("Source download budget exhausted") from None
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"{adapter} download exited with status {error.returncode}") from None


if __name__ == "__main__":
    adapter, scratch, day, selectors = sys.argv[1:]
    origins = download(adapter, Path(scratch), date.fromisoformat(day), set(json.loads(selectors)))
    json.dump(origins, sys.stdout)
