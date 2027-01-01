"""Delete what recent runs no longer reach.

Kept: the registry; whole completed runs, newest first, while they fit the storage budget,
each with every action recorded during it and the newest render of its result; the latest
website render, even if its update run was pruned; everything those reach by links, part
links and stored MediaObjects (including images downloaded or resized from a kept image
or URL); and anything a run still going wrote.
"""

import json
from collections import defaultdict
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from .graph import Graph
from .site.pages import BASE_URL
from .store import registry
from .telemetry import span

if TYPE_CHECKING:
    from collections.abc import Callable

COMPLETED = "https://schema.org/CompletedActionStatus"
ACTIVE = "https://schema.org/ActiveActionStatus"
# R2's free tier stores 10 GB; the rest is headroom for a run in progress.
BUDGET = 9 * 10**9


def _links(value, found: list[str], strings: set[str]) -> None:
    if isinstance(value, dict):
        if isinstance(iri := value.get("@id"), str) and iri and not iri.startswith(("#", "http", "ni:")):
            found.append(iri.partition("#")[0])
        for item in value.values():
            _links(item, found, strings)
    elif isinstance(value, list):
        for item in value:
            _links(item, found, strings)
    elif isinstance(value, str):
        strings.add(value)


def _list(value) -> list:
    return value if isinstance(value, list) else [value] if value else []


def _reach(
    roots: list[Path],
    stored: set[Path],
    media: dict[Path, dict],
    links: Callable[[Path], tuple[set[Path], set[str]]],
) -> tuple[set[Path], set[str]]:
    """Entities `roots` reach by links, part links and stored media, and the assets they name."""
    reached: set[Path] = set()
    strings: set[str] = set()
    pending = [path.resolve() for path in roots]

    while pending:
        path = pending.pop()
        if path in reached or path not in stored:
            continue
        reached.add(path)
        targets, values = links(path)
        pending.extend(targets - reached)
        strings.update(values)

    # Media stored from kept media or kept URLs: downloaded and resized images.
    changed = True
    while changed:
        changed = False
        sources = strings | {media[path]["contentUrl"] for path in reached if path in media}
        for path, entity in media.items():
            if path not in reached and entity.get("isBasedOn") in sources:
                reached.add(path)
                strings.update(v for v in entity.values() if isinstance(v, str))
                changed = True
    return reached, {media[path]["sha256"] for path in reached if path in media}


def prune(graph: Graph, keep: int | None = None, budget: int = BUDGET) -> tuple[int, int]:
    """Delete what the kept runs do not reach; return how many entities and assets were deleted.

    Runs are kept whole, newest first: each with every action recorded during it, the newest
    render of its result, and all they reach. The newest completed run is always kept; older
    ones while everything kept fits in `budget` bytes, at most `keep` runs when given.
    A run still going is never pruned, nor anything it wrote.
    """
    with span("Inventory stored runs and media"):
        action_paths = [
            path for kind in ("UpdateAction", "DownloadAction", "CreateAction") for path in graph.entities(kind)
        ]
        action_bytes = graph.store.get_many([graph.key(path) for path in action_paths])
        actions = dict(zip(action_paths, map(json.loads, action_bytes), strict=True))
        runs = sorted(
            (
                (action["endTime"], action["startTime"], path)
                for path, action in actions.items()
                if path.parent.name == "UpdateAction" and action.get("actionStatus") == COMPLETED and "result" in action
            ),
            reverse=True,
        )
        # Separate maintenance follows the same rule as inline pruning: wait for a clean update.
        if not runs or any(
            action.get("error") and action["endTime"] >= runs[0][0]
            for path, action in actions.items()
            if path.parent.name == "UpdateAction"
        ):
            return 0, 0
        stored = {graph.path_of(key) for key in graph.store.list("schema/") if not registry(key)}
        media_paths = [path for path in stored if path.parent.name in ("ImageObject", "DataDownload")]
        documents = graph.store.get_many([graph.key(path) for path in media_paths])
        media = dict(zip(media_paths, map(json.loads, documents), strict=True))
        datasets = [path for path in stored if path.parent.name == "Dataset"]
        graph.prefetch(datasets)
        distributions = [
            graph.resolve(path, value)
            for path in datasets
            if isinstance(value := graph.read(path).get("distribution"), dict) and "@id" in value
        ]
        graph.prefetch_content([media[path] for path in distributions if path in media])

    @cache
    def read(path: Path) -> dict:
        if path in actions:
            return actions[path]
        if path in media:
            return media[path]
        return graph.read(path)

    @cache
    def links(path: Path) -> tuple[set[Path], set[str]]:
        entity = read(path)
        found: list[str] = []
        strings: set[str] = set()
        _links(entity, found, strings)
        if path.parent.name == "Dataset" and isinstance(entity.get("distribution"), dict):
            # Parts link relative to their Dataset.
            _links(list(graph.parts(path).values()), found, strings)
        return {graph.resolve(path, iri) for iri in set(found)}, strings

    with span("Find objects to retain"):
        renders = defaultdict(list)
        site_renders = []
        for path, action in actions.items():
            if "@id" not in action.get("result", {}) or action.get("actionStatus") != COMPLETED:
                continue
            result = graph.resolve(path, action["result"])
            if not graph.exists(result):
                continue
            document = read(result)
            if isinstance(based := document.get("isBasedOn"), dict):
                renders[graph.resolve(result, based)].append((action["startTime"], path))
            if path.parent.name == "CreateAction" and document.get("url") == BASE_URL:
                site_renders.append((action["endTime"], result, path))
        last_site = max(site_renders, default=None)
        reached: set[Path] = set()
        hashes: set[str] = set()
        used = 0
        for count, (end, start, run) in enumerate(runs):
            if count and keep is not None and count >= keep:
                break
            roots = [run, *(path for path, action in actions.items() if start <= action["startTime"] <= end)]
            # Updates can prune before they render. Keep the URL ledger of the last render.
            if count == 0 and last_site:
                roots.append(last_site[2])
            result = graph.resolve(run, actions[run]["result"])
            outside = (render for render in renders.get(result, ()) if not start <= render[0] <= end)
            if newest := max(outside, default=None):
                roots.append(newest[1])
            entities, assets = _reach(roots, stored, media, links)
            added = sum(graph.store.size(graph.key(path)) for path in entities - reached) + sum(
                graph.store.size(f"assets/{sha}") for sha in assets - hashes if graph.store.exists(f"assets/{sha}")
            )
            if count and used + added > budget:
                break
            reached |= entities
            hashes |= assets
            used += added
        # A run still going keeps every action recorded since it started and what they reach.
        going = [
            action["startTime"]
            for path, action in actions.items()
            if path.parent.name == "UpdateAction" and action.get("actionStatus") == ACTIVE
        ]
        unfinished = [path for path, action in actions.items() if going and action["startTime"] >= min(going)]
        unfinished_reach, unfinished_assets = _reach(unfinished, stored, media, links)
        reached |= unfinished_reach
        hashes |= unfinished_assets
        entities = sorted(graph.key(path) for path in stored - reached)
        assets = sorted(key for key in graph.store.list("assets/") if key.removeprefix("assets/") not in hashes)
    with span("Delete unretained objects", **{"prune.entities": len(entities), "prune.assets": len(assets)}):
        graph.store.delete(entities + assets)
    return len(entities), len(assets)


def main() -> None:
    import argparse

    from .graph import DATA

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--keep", type=int, help="At most this many completed runs; default: as many as fit")
    cli.add_argument("--data", type=Path, default=DATA)
    cli.add_argument("--production", action="store_true", help="Prune the production R2 store")
    args = cli.parse_args()
    from .pipeline import open_store

    store = open_store(args.data.resolve(), production=args.production)
    entities, assets = prune(Graph(args.data.resolve(), store), args.keep)
    print(json.dumps({"entities": entities, "assets": assets}))
