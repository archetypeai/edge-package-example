#!/usr/bin/env python3
"""Register an edge-ready copy of a blueprint: the same graph, models and values, with connectors
that name a concrete `kind`, so the delivery image can run on its own.

    set -a; . ./.env.prod; set +a
    python3 make_edge_blueprint.py --source blp_... --key omega-aursad-w256-edge
    python3 make_edge_blueprint.py --source blp_... --key omega-aursad-w256-http --transport http
    python3 make_edge_blueprint.py --source blp_... --key omega-aursad-w256-ws --transport websocket

Why: a platform blueprint leaves `kind` (and the input files) out of its connectors, because the
platform's runner fills them in for each session. A delivery image has no runner, and a platform
edge build passes no connectors, so the builder's
`agent_runtime check` cannot resolve the blueprint and the build fails. This copy names a
concrete transport instead:

    file          CSV in, JSONL out, both under /data (mount it at `docker run`); runs once, a batch
    http          a served endpoint on :9093 — POST /v0.5/query or /records, one window per request
    websocket     a WebSocket server on :9092 — send rows, receive results, ws://host:9092/ws/<channel>
    http-minimal  http with nothing transport-specific (no `protocols`), so one image runs as any
                  transport: a `connectors:` override in the run-time config.yaml picks http (add
                  `protocols` for /records), websocket, file or an MQTT broker. Sensor agents only.

Registering a blueprint in a project needs the developer or admin role, and a project you can
modify. The copy goes into the source blueprint's project.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys

import requests


# The fields that pick and address a connector. They are replaced; everything else in its config
# (a source's data_columns and timestamp_column, say) is kept.
ADDRESSING = ("format", "kind", "inputs", "path", "protocols", "channel")

# What each transport serves over HTTP, per agent family. A source and its reply sink must name
# the same protocols to pair into one endpoint (default bind 0.0.0.0:9093).
PROTOCOLS = {
    # POST /v0.5/query answers positionally, POST /records with named columns.
    "records": ["atai-direct-query", "atai-records"],
    # Video + text in (TVA, MGA): the platform's /v0.5/query body.
    "multimodal": ["atai-direct-query"],
    # Chat (the Fusion model): /v0.5/query and the OpenAI-compatible /v1/chat/completions and
    # /v1/responses.
    "conversation": ["atai-direct-query", "openai-chat-completions", "openai-responses"],
}


def family(document: dict) -> str:
    """Which kind of agent the blueprint is, read off its source connector."""
    keys = {c["key"] for c in document["connectors"].values()}
    if "ConversationSource" in keys:
        return "conversation"
    if "MultiModalSource" in keys:
        return "multimodal"
    return "records"


def transport_config(
    args: argparse.Namespace, connector_key: str, source_format: str | None, agent: str
) -> dict:
    """The connector fields for one transport. Every agent_runtime binary is built with the
    `serving` and `websocket` features, so all three work in a delivery image (as long as its
    flavor carries the agent's nodes: Newton-Fusion is in the CUDA flavors only)."""
    is_source = connector_key.endswith("Source")
    if args.transport == "http-minimal":
        # A run-time override can add or change a connector's fields, never remove one; with no
        # `protocols` here, nothing ever needs removing. Serves /v0.5/query as built.
        if agent != "records":
            raise SystemExit("--transport http-minimal is tested for sensor agents (RecordsSource/RecordsSink) only")
        return {"format": "serving", "kind": "http"}
    if args.transport == "http":
        return {"format": "serving", "kind": "http", "protocols": PROTOCOLS[agent]}
    if agent == "conversation":
        raise SystemExit("a conversation agent (the Fusion model) is served over HTTP only: --transport http")

    if args.transport == "file":
        if connector_key == "MultiModalSource":
            # One request per line: {"id", "inputs": [{"type": "video", …}, {"type": "text", …}]}
            return {"format": "jsonl", "kind": "file", "inputs": [args.input or "/data/input.jsonl"]}
        if is_source:
            return {"format": "csv", "kind": "file", "inputs": [args.input or "/data/input.csv"]}
        # A per-request JSON sink (TVA, MGA) appends one document per request to a .jsonl path.
        sink_format = "json/per-request" if source_format == "json/per-request" else "jsonl"
        return {"format": sink_format, "kind": "file", "path": args.output}

    # WebSocket server (default 0.0.0.0:9092): a source and a sink on one channel share one
    # connection at ws://host:9092/ws/<channel>; the first client to connect is the producer.
    if connector_key == "MultiModalSource":
        return {"format": "paired", "kind": "websocket", "channel": args.channel}
    if source_format == "json/per-request":
        return {"format": "json/per-request", "kind": "websocket", "channel": args.channel}
    return {"format": "json", "kind": "websocket", "channel": args.channel}


def find_canonical(session: requests.Session, base: str, key: str) -> str:
    """The blp_ id of the canonical blueprint with this key on this deployment."""
    cursor = None
    while True:
        params = {"limit": 200, **({"cursor": cursor} if cursor else {})}
        response = session.get(f"{base}/api/agents/blueprints", params=params, timeout=60)
        response.raise_for_status()
        page = response.json()
        for blueprint in page.get("data", []):
            if blueprint.get("blueprint_key") == key and blueprint.get("is_canonical"):
                return blueprint["id"]
        cursor = page.get("next_cursor")
        if not page.get("has_more") or not cursor:
            raise SystemExit(f"no canonical blueprint with key {key!r} on {base}")


def find_in_project(session: requests.Session, base: str, project_id: str, key: str) -> dict | None:
    """The blueprint with this key in this project, with its document, or None."""
    cursor = None
    while True:
        params = {"limit": 200, **({"cursor": cursor} if cursor else {})}
        response = session.get(f"{base}/api/agents/blueprints", params=params, timeout=60)
        response.raise_for_status()
        page = response.json()
        for blueprint in page.get("data", []):
            if blueprint.get("blueprint_key") == key and blueprint.get("project_id") == project_id:
                full = session.get(f"{base}/api/agents/blueprints/{blueprint['id']}", timeout=60)
                full.raise_for_status()
                return full.json()
        cursor = page.get("next_cursor")
        if not page.get("has_more") or not cursor:
            return None


def same_copy(a: dict, b: dict) -> bool:
    """Whether two blueprint documents are the same edge copy: connectors and values."""
    return a.get("connectors") == b.get("connectors") and a.get("values") == b.get("values")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--source", help="blp_ id of the blueprint to copy")
    src.add_argument(
        "--source-key",
        help="the blueprint_key of the platform's canonical blueprint to copy (e.g. omega-embeddings); "
        "the same in every environment, unlike its blp_ id",
    )
    parser.add_argument("--key", required=True, help="blueprint_key for the copy")
    parser.add_argument("--name", help="display name (default: the source's, plus ' (edge)')")
    parser.add_argument(
        "--transport",
        default="file",
        choices=["file", "http", "websocket", "http-minimal"],
        help="file: CSV in, JSONL out under /data (batch). http: one window per POST on :9093. "
        "websocket: rows in, results out on ws://…:9092/ws/<channel>. http-minimal: http as built, "
        "switched to any transport by the run-time config.yaml (sensor agents)",
    )
    parser.add_argument(
        "--project", help="project to register the copy in (default: the source's; required for a platform blueprint)"
    )
    parser.add_argument(
        "--input", help="file: what the image reads (default /data/input.csv, or /data/input.jsonl for video)"
    )
    parser.add_argument("--output", default="/data/output.jsonl", help="file: the JSONL it writes")
    parser.add_argument("--channel", default="default", help="websocket: the channel (URL path)")
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="set one of the blueprint's values in the copy, e.g. --set window_size=256 (VALUE is "
        "read as JSON when it parses, else as a string); repeatable",
    )
    parser.add_argument("--dry-run", action="store_true", help="print the connectors, register nothing")
    args = parser.parse_args()

    base = os.environ.get("ATAI_API_URL") or os.environ.get("ATAI_API_ENDPOINT", "").removesuffix("/api")
    api_key = os.environ.get("ATAI_API_KEY")
    if not base or not api_key:
        raise SystemExit("set ATAI_API_URL (or ATAI_API_ENDPOINT) and ATAI_API_KEY")
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {api_key}"
    print(f"endpoint: {base}", file=sys.stderr)

    if args.source_key:
        args.source = find_canonical(session, base, args.source_key)
        print(f"source: canonical {args.source_key} = {args.source}", file=sys.stderr)
    response = session.get(f"{base}/api/agents/blueprints/{args.source}", timeout=60)
    if response.status_code in (401, 403, 404):
        raise SystemExit(
            f"{args.source}: {response.status_code} from {base}. Is that the deployment the "
            "blueprint lives on, and is ATAI_API_KEY for it? A variable exported by your shell "
            "profile wins unless you load .env.prod into the shell: set -a; . ./.env.prod; set +a"
        )
    response.raise_for_status()
    source = response.json()
    # A platform blueprint (outside any project, e.g. the Fusion model's) goes into --project.
    project_id = args.project or source.get("project_id")
    if not project_id:
        raise SystemExit(f"{args.source} is outside any project: name one with --project prj_…")

    document = copy.deepcopy(source["document"])
    document.pop("blueprint_id", None)
    document["name"] = args.name or f"{source['name']} (edge, {args.transport})"
    values = document.setdefault("values", {})
    for item in args.set:
        name, sep, raw = item.partition("=")
        if not sep or name not in values:
            raise SystemExit(f"--set {item!r}: the blueprint's values are {', '.join(sorted(values))}")
        try:
            values[name] = json.loads(raw)
        except json.JSONDecodeError:
            values[name] = raw
        print(f"value {name} = {values[name]!r}", file=sys.stderr)
    agent = family(document)
    connectors = document["connectors"]
    for name, connector in connectors.items():
        key = connector["key"]
        if not key.endswith(("Source", "Sink")):
            raise SystemExit(f"connector {name!r} is a {key}, which this script does not know")
        config = connector.setdefault("config", {})
        original_format = config.get("format")
        for field in ADDRESSING:
            config.pop(field, None)
        config.update(transport_config(args, key, original_format, agent))

    print(f"agent family: {agent}", file=sys.stderr)
    print(json.dumps(connectors, indent=2))
    if args.dry_run:
        return

    body = {"blueprint_key": args.key, "project_id": project_id, "document": document}
    response = session.post(f"{base}/api/agents/blueprints", json=body, timeout=60)
    if response.status_code == 409:
        # The key is taken in this project: by an earlier run from another folder or clone, or by
        # a teammate. Reuse that copy when it is the same edge copy; otherwise ask for a new key.
        existing = find_in_project(session, base, project_id, args.key)
        if existing and same_copy(existing["document"], document):
            print(f"registered {existing['id']}  key={args.key}  project={project_id}  "
                  "(already registered with these connectors and values: reused)")
            return
        raise SystemExit(
            f"{args.key!r} is already an edge copy in {project_id}, with other connectors or values"
            f"{' (' + existing['id'] + ')' if existing else ''}: choose another --key, or delete that one")
    if response.status_code >= 400:
        raise SystemExit(f"POST /api/agents/blueprints -> {response.status_code}: {response.text[:1000]}")
    created = response.json()
    print(f"registered {created['id']}  key={created['blueprint_key']}  project={created.get('project_id')}")


if __name__ == "__main__":
    main()
