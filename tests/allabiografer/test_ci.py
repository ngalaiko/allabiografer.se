from datetime import datetime

import pytest

from allabiografer.ci import STOCKHOLM, release_id
from allabiografer.pipeline import COMPLETED


def test_deploy_requires_current_programme(graph):
    with pytest.raises(SystemExit, match="has not started"):
        release_id(graph.store, "rev", datetime(2027, 1, 1, 1, tzinfo=STOCKHOLM))

    completed = {
        "actionStatus": COMPLETED,
        "startTime": "2026-12-30T23:13:00+00:00",
        "endTime": "2026-12-30T23:20:00+00:00",
        "result": {"@id": "../Dataset/old.jsonld"},
    }
    graph.save("UpdateAction", "previous", completed)
    before = datetime(2027, 1, 1, 0, 12, tzinfo=STOCKHOLM)
    due = before.replace(minute=13)
    assert release_id(graph.store, "rev", before)
    with pytest.raises(SystemExit, match="has not started"):
        release_id(graph.store, "rev", due)

    for status in ("ActiveActionStatus", "FailedActionStatus"):
        graph.save(
            "UpdateAction", "today", {"startTime": due.isoformat(), "actionStatus": f"https://schema.org/{status}"}
        )
        with pytest.raises(SystemExit, match="did not finish"):
            release_id(graph.store, "rev", due)

    # A source problem can still leave a usable programme with retained screenings.
    graph.save(
        "UpdateAction",
        "today",
        completed | {"startTime": due.isoformat(), "endTime": due.isoformat(), "error": {"name": "one feed failed"}},
    )
    assert release_id(graph.store, "rev", due) != release_id(graph.store, "new", due)
