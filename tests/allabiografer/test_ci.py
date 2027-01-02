from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from allabiografer import ci
from allabiografer.ci import STOCKHOLM, release_id
from allabiografer.pipeline import COMPLETED


def test_deploy_waits_for_long_prune_before_reclaiming_lock(monkeypatch):
    store = Mock()
    monkeypatch.setenv("TANGLED_PIPELINE_ID", "deploy")
    sleep = Mock()
    monkeypatch.setattr(ci.time, "sleep", sleep)
    store.client.get_object.side_effect = [
        {
            "Body": Mock(),
            "Metadata": {"job": "prune"},
            "LastModified": datetime.now(UTC) - timedelta(minutes=age),
            "ETag": "prune-lock",
        }
        for age in (20, 62)
    ]
    store.client.put_object.return_value = {"ETag": "deploy-lock"}
    with ci.exclusive(store, "deploy"):
        sleep.assert_called_once_with(15)
        assert store.client.put_object.call_args.kwargs["IfMatch"] == "prune-lock"
    store.client.delete_object.assert_called_once_with(
        Bucket=store.bucket, Key="ci/production.lock", IfMatch="deploy-lock"
    )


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
