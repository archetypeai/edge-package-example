#!/usr/bin/env python3
"""Build an encrypted edge delivery image on the platform, download it, verify it, run it.

    set -a; . ./.env.prod; set +a     # ATAI_API_KEY, ATAI_API_ENDPOINT (or ATAI_API_URL)
    python3 build_edge_image.py --blueprint blp_... --arch arm64 --out ./delivery-<name>

    # resume a build whose script run died (reuses the key already in --out):
    python3 build_edge_image.py --package-id pkg_... --out ./delivery-<name>

Works for any edge-ready blueprint that lives in a project (see make_edge_blueprint.py).

The flow:

    1. mint an age keypair               — the platform only ever sees the public half
    2. POST /api/agents/packages         — target {kind: edge, arch, flavor}, recipient
    3. poll GET  …/packages/{id}         — building -> ready | failed | cancelled | interrupted
    4. read output_artifacts, download   — checked against the sha256 the build announced
    5. verify it is really sealed        — each asset's own magic header, not the manifest's word
    6. export the editable files         — config.yaml + connectors, to wire the image to data
    7. print how to docker run it with the private key

**The key is yours alone.** `recipient` is the public half (`age1…`). The platform never sees the
private half, so lose `<out>/asset-key.txt` and the image is scrap — back it up. The script refuses
to overwrite an existing key, so one --out directory holds exactly one build.

**Bring your own key** with `--recipient age1…` (from `age-keygen -y <key file>`): no keypair is
minted, the private half stays wherever you keep it, and the public key is recorded in
`<out>/recipient.txt` for a `--package-id` resume.

**Architecture is not guessed.** `--arch` is required by the platform: arm64 is the edge fleet
(Jetson Thor, GB10) and runs natively on Apple Silicon; amd64 only for x86 devices.

**Flavor picks the runtime.** `wolfi` (default) and `ubuntu` are CPU builds on either
architecture. `wolfi-cuda` is the GPU build: one image per architecture serves every NVIDIA board
of it (on arm64, the DGX Spark and the Jetson Thor), because the runtime compiles its GPU kernels
on the device when it starts. The older names `wolfi-cuda90`, `wolfi-cuda110` and `wolfi-cuda120`
are still accepted by the platform and build `wolfi-cuda`. A GPU flavor where no CUDA builder runs
is refused with a 501.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path

import requests

# The env var the runtime reads the private key from, on the device, at run time
# (`atai_asset_crypto::ENV_ASSET_KEY`).
ENV_ASSET_KEY = "AGENT_ASSET_KEY"

# First 12 bytes of every encrypted asset file. The runtime decides
# per file from this header, so it is the authoritative test; the manifest is observability only.
ASSET_MAGIC = b"ATAIASSETEN1"

PACKAGE_MANIFEST = "package-manifest.json"

# What the build seals: everything under artifacts/ and the blueprints. config.yaml and the
# connector files stay readable on purpose — they are the deployment's bindings, which you edit.
SEALED_PREFIX = "artifacts/"
EDITABLE = ("config.yaml", "connectors/")

FLAVORS = ["wolfi", "ubuntu", "wolfi-cuda"]
TERMINAL = {"ready", "failed", "cancelled", "interrupted"}


@dataclass
class Artifact:
    """One `output_artifacts` entry: the delivery image, and what the build says it is."""

    ref: str  # presigned URL, valid 20 min — minted per read, never stored
    filename: str | None
    num_bytes: int | None
    sha256: str | None
    expires_at: str


# --- API ------------------------------------------------------------------------------------------


def api(session: requests.Session, base: str, method: str, path: str, **kw) -> requests.Response:
    """One call against the public API, with the platform's error envelope unpacked.

    Errors are `{"errors": [{"code", "message", "suggestion", "error_uid"}]}`. Worth recognising:
        400  arch/flavor missing, unknown or an impossible pair; recipient not an age1… key
        403  blueprint not available to your org, or its project is not yours to modify; or
             edge builds not enabled for your organization (a per-organization switch)
        404  blueprint not visible to your org, or in a project you cannot see
        501  this deployment does not build edge (or GPU) deliveries
    """
    response = session.request(method, f"{base.rstrip('/')}{path}", timeout=60, **kw)
    if response.status_code >= 400:
        hint = ""
        if response.status_code == 403 and "not enabled for this organization" in response.text:
            hint = (
                "\n  Edge builds are switched on per organization, and yours is not enabled yet: "
                "contact Archetype AI support (support@archetypeai.dev) to enable it. Packages "
                "already built can still be downloaded with --package-id."
            )
        elif response.status_code in (401, 403, 404):
            hint = (
                f"\n  Asked {base}. Is that the deployment this id lives on, and is ATAI_API_KEY "
                "for it? A variable exported by your shell profile wins unless you load .env.prod "
                "into the shell: set -a; . ./.env.prod; set +a"
            )
        raise SystemExit(
            f"{method} {path} -> {response.status_code}: {error_detail(response)}{hint}"
        )
    return response


def error_detail(response: requests.Response) -> str:
    try:
        errors = response.json().get("errors", [])
        detail = "; ".join(
            " ".join(filter(None, (e.get("message"), e.get("suggestion")))) for e in errors
        )
    except ValueError:
        detail = response.text[:500]
    return detail or "(no body)"


# --- keys -----------------------------------------------------------------------------------------


def mint_keypair(out_dir: Path) -> tuple[str, Path]:
    """Generate the keypair with `age-keygen`; return (public recipient, private key path).

    `atai_asset_crypto` borrows age's key format only — the asset format is ours, so a stock `age`
    binary cannot open a delivery even with the right key. The file is created 0600 before any
    bytes land in it, and never over an existing key.
    """
    if shutil.which("age-keygen") is None:
        raise SystemExit("age-keygen not found — `brew install age` (and put /opt/homebrew/bin on PATH)")

    key_path = out_dir / "asset-key.txt"
    if key_path.exists():
        raise SystemExit(
            f"{key_path} already exists and may be the only key for an earlier image — "
            "use a fresh --out, or --package-id to resume that build"
        )
    key_path.touch(mode=0o600)
    key_path.chmod(0o600)
    key_path.write_text(
        subprocess.run(["age-keygen"], capture_output=True, text=True, check=True).stdout
    )

    recipient = read_recipient(key_path)
    print(f"keypair: {recipient}")
    print(f"  private key -> {key_path}  (0600; never sent to the platform — BACK IT UP)")
    return recipient, key_path


def read_recipient(key_path: Path) -> str:
    """The public key from age-keygen's `# public key: age1…` comment."""
    for line in key_path.read_text().splitlines():
        if line.startswith("# public key:"):
            return line.split(":", 1)[1].strip()
    raise SystemExit(f"no `# public key:` line in {key_path}")


def given_recipient(recipient: str, out_dir: Path) -> str:
    """A public key you already hold the private half of. Recorded in `<out>/recipient.txt`, so a
    `--package-id` resume knows which key the build is bound to."""
    recipient = recipient.strip()
    if recipient.upper().startswith("AGE-SECRET-KEY"):
        raise SystemExit(
            "--recipient was given a PRIVATE key. Pass the public key (age1…), which "
            "`age-keygen -y <key file>` prints; the private key never goes to the platform"
        )
    if not recipient.startswith("age1") or any(c.isspace() for c in recipient):
        raise SystemExit(f"--recipient must be an age public key (age1…), got {recipient!r}")
    (out_dir / "recipient.txt").write_text(recipient + "\n")
    print(f"recipient: {recipient}  (your key; the private half stays wherever you keep it)")
    return recipient


def existing_key(out_dir: Path) -> tuple[str, Path | None]:
    """The key an earlier run in `out_dir` built for: one it minted, or one given by --recipient."""
    key_path = out_dir / "asset-key.txt"
    if key_path.exists():
        return read_recipient(key_path), key_path
    recipient_path = out_dir / "recipient.txt"
    if recipient_path.exists():
        return recipient_path.read_text().strip(), None
    raise SystemExit(
        f"--package-id needs the original run's {key_path} or {recipient_path}, or --recipient"
    )


# --- build ----------------------------------------------------------------------------------------


def create_package(
    session: requests.Session,
    base: str,
    *,
    blueprint_id: str,
    arch: str,
    flavor: str,
    recipient: str,
    name: str,
    description: str,
) -> dict:
    """POST the package. Returns the 202 body: a `building` row.

    Everything that can be refused is refused here, before a job exists, so a bad request costs a
    round trip rather than half an hour of build.
    """
    body = {
        "blueprint_ids": [blueprint_id],  # a blp_ id pins an immutable version
        "target": {"kind": "edge", "arch": arch, "flavor": flavor},
        "recipient": recipient,
        "name": name,
        "description": description,
    }
    package = api(session, base, "POST", "/api/agents/packages", json=body).json()

    # The server's own answer to "did my key register". If False on an edge package, stop.
    if not package.get("encrypted"):
        raise SystemExit(
            f"{package['id']} came back encrypted={package.get('encrypted')!r} — the recipient did "
            "not register. Do not ship anything this build produces."
        )
    target = package["target"]
    print(
        f"created {package['id']}  arch={target.get('arch')}  flavor={target.get('flavor')}  "
        f"encrypted=True  status={package['status']}"
    )
    return package


def check_recipient(package: dict, recipient: str) -> None:
    """On resume: the package must be bound to the key in --out, or the download is unopenable."""
    bound = package.get("recipient")
    if bound and bound != recipient:
        raise SystemExit(
            f"{package['id']} is encrypted to {bound}, not to the key in --out ({recipient})"
        )


def wait_for_build(
    session: requests.Session,
    base: str,
    package_id: str,
    *,
    poll_seconds: int,
    timeout_minutes: int,
) -> dict:
    """Poll until the build stops. Expect tens of minutes.

    A cluster without capacity leaves the job queued and the status simply stays `building`.
    `failed` means retrying will not help; `interrupted` means a rebuild may succeed.
    Network errors and 5xx are retried — the build runs on regardless of this script.
    """
    url = f"{base.rstrip('/')}/api/agents/packages/{package_id}"
    deadline = time.monotonic() + timeout_minutes * 60
    last = None
    while True:
        package = None
        try:
            response = session.get(url, timeout=60)
            if response.status_code >= 500:
                print(f"  {time.strftime('%H:%M:%S')}  poll got {response.status_code}, retrying")
            elif response.status_code >= 400:
                raise SystemExit(f"GET {url} -> {response.status_code}: {error_detail(response)}")
            else:
                package = response.json()
        except requests.RequestException as e:
            print(f"  {time.strftime('%H:%M:%S')}  poll failed ({e.__class__.__name__}), retrying")

        if package:
            status = package["status"]
            if status != last:
                print(f"  {time.strftime('%H:%M:%S')}  {status}")
                last = status
            if status in TERMINAL:
                if status != "ready":
                    raise SystemExit(
                        f"build ended {status}: {package.get('error') or '(no error recorded)'}"
                    )
                return package

        if time.monotonic() > deadline:
            raise SystemExit(
                f"still {last} after {timeout_minutes} min — the build is not lost. Resume with "
                f"--package-id {package_id} and the same --out"
            )
        time.sleep(poll_seconds)


# --- download -------------------------------------------------------------------------------------


def read_artifact(session: requests.Session, base: str, package_id: str) -> Artifact:
    """Read the package to mint a fresh 20-minute download link. Call immediately before download.

    `output_artifacts` is on the detail endpoint only. A `ready` edge package without one means the
    deployment cannot reach the object store, (rebuild it).
    """
    package = api(session, base, "GET", f"/api/agents/packages/{package_id}").json()
    artifacts = package.get("output_artifacts")
    if not artifacts:
        raise SystemExit(f"{package_id} is {package['status']} but carries no output_artifacts")
    entry = artifacts[0]
    return Artifact(
        ref=entry["ref"],
        filename=entry.get("filename"),
        num_bytes=entry.get("num_bytes"),
        sha256=entry.get("sha256"),
        expires_at=entry["expires_at"],
    )


def download(fresh_artifact, dest_dir: Path, attempts: int = 30) -> Path:
    """Stream the archive to disk and check it against the build's sha256.

    `fresh_artifact()` reads the package for a new 20-minute link. The link points straight at
    object storage, so it must NOT carry the API key: a bare `requests.get`, not the authenticated
    session. An already-complete download is reused. A dropped or stalled connection resumes where
    it stopped (an HTTP Range request on a fresh link), here or on a rerun, from `<file>.part`.
    """
    artifact = fresh_artifact()
    # The archive is an uncompressed tar: it is ciphertext, which does not compress.
    dest = dest_dir / (artifact.filename or "delivery.tar")
    if artifact.sha256 and dest.exists() and file_sha256(dest) == artifact.sha256:
        print(f"{dest} already downloaded and matches the build's sha256")
        return dest

    total = artifact.num_bytes or 0
    expected_mb = total / 1e6
    partial = dest.with_suffix(dest.suffix + ".part")
    have = partial.stat().st_size if partial.exists() else 0
    if total and have > total:
        partial.unlink()
        have = 0
    print(f"downloading {dest.name} ({expected_mb:.0f} MB)"
          + (f", resuming at {have / 1e6:.0f} MB" if have else ""))
    for attempt in range(1, attempts + 1):
        if total and have >= total:
            break
        if attempt > 1:
            artifact = fresh_artifact()
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with requests.get(artifact.ref, stream=True, timeout=(30, 120), headers=headers) as response:
                if have and response.status_code == 200:   # the server ignored Range: start over
                    have = 0
                elif have and response.status_code != 206:
                    response.raise_for_status()
                else:
                    response.raise_for_status()
                with partial.open("ab" if have else "wb") as handle:
                    for chunk in response.iter_content(chunk_size=8 << 20):
                        handle.write(chunk)
                        have += len(chunk)
                        if total:
                            print(f"\r  {have / 1e6:.0f} / {expected_mb:.0f} MB", end="", flush=True)
            if not total:
                break
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as e:
            print(f"\n  connection dropped at {have / 1e6:.0f} MB ({type(e).__name__}); "
                  f"resuming ({attempt}/{attempts})", flush=True)
            time.sleep(min(60, 5 * attempt))
    print()

    if total and have != total:
        raise SystemExit(f"download incomplete ({have} of {total} bytes): run the same command again "
                         f"to resume from {partial}")
    if artifact.sha256:
        print("checking the sha256 …", flush=True)
        got = file_sha256(partial)
        if got != artifact.sha256:
            partial.unlink()
            raise SystemExit(f"sha256 MISMATCH (deleted the download)\n  announced  {artifact.sha256}\n  downloaded {got}")
        print(f"sha256 matches the build: {artifact.sha256}")
    else:
        print("WARNING: the build published no sha256 — the download is unverified")
    partial.rename(dest)
    return dest


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- verify ---------------------------------------------------------------------------------------


def load_image(archive: Path) -> str:
    """`docker load` the archive and return the image reference it registered."""
    output = subprocess.run(
        ["docker", "load", "-i", str(archive)], capture_output=True, text=True, check=True
    ).stdout
    # "Loaded image: agent-delivery:pkg_…" or "Loaded image ID: sha256:…"
    for line in output.splitlines():
        if line.startswith("Loaded image"):
            return line.split(": ", 1)[1].strip()
    raise SystemExit(f"could not parse docker load output: {output!r}")


def verify_and_export(image: str, recipient: str, config_dir: Path) -> None:
    """Confirm the assets are sealed to our key, and export the editable files.

    The image is distroless (no shell, no tar), so it is read through `docker export` — streamed
    straight into tarfile, so the weights are never written to disk a second time. Each file is
    judged by its first 12 bytes, exactly what the runtime looks at. The manifest's `encryption`
    block is checked too, but only as a statement of intent.

    config.yaml, connectors/ and the manifest are written to `config_dir` for inspection; the
    runtime reads its config from /app/config.yaml (AGENT_RUNTIME_CONFIG), so an edited copy can be
    bind-mounted over it.
    """
    container = subprocess.run(
        ["docker", "create", image], capture_output=True, text=True, check=True
    ).stdout.strip()
    sealed: list[str] = []
    plaintext: list[str] = []
    manifest = None
    try:
        export = subprocess.Popen(["docker", "export", container], stdout=subprocess.PIPE)
        assert export.stdout is not None
        with tarfile.open(fileobj=export.stdout, mode="r|") as tar:
            for member in tar:
                if not member.isfile() or not member.name.startswith("app/"):
                    continue
                rel = member.name.removeprefix("app/")
                handle = tar.extractfile(member)
                assert handle is not None

                if rel == PACKAGE_MANIFEST:
                    data = handle.read()
                    manifest = json.loads(data)
                    write_exported(config_dir, rel, data)
                elif rel.startswith(SEALED_PREFIX) or rel.endswith("blueprint.yaml"):
                    is_sealed = handle.read(len(ASSET_MAGIC)) == ASSET_MAGIC
                    (sealed if is_sealed else plaintext).append(rel)
                    print(f"  {'sealed   ' if is_sealed else 'PLAINTEXT'}  {rel}")
                elif rel.startswith(EDITABLE):
                    write_exported(config_dir, rel, handle.read())
                    print(f"  editable   {rel}")
        if export.wait() != 0:
            raise SystemExit(f"docker export {container} failed")
    finally:
        subprocess.run(["docker", "rm", container], capture_output=True, check=False)

    encryption = (manifest or {}).get("encryption")
    if not encryption:
        raise SystemExit("the manifest declares NO encryption — do not ship or run this image")
    print(f"  manifest: scheme={encryption['scheme']}  recipient={encryption['recipient']}")
    if encryption["recipient"] != recipient:
        raise SystemExit("the image is bound to a DIFFERENT key than this run's — your private key will not open it")
    if plaintext:
        raise SystemExit(f"{len(plaintext)} asset(s) shipped in the clear — do not ship this image")
    if not sealed:
        raise SystemExit("found no assets at all under /app/artifacts — the image looks empty")
    print(f"  {len(sealed)} asset(s) sealed to {recipient}")
    print(f"  editable files -> {config_dir}")


def write_exported(config_dir: Path, rel: str, data: bytes) -> None:
    dest = config_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)


@dataclass
class Transport:
    """How data gets in and out of the image, read off the blueprint's Records connectors."""

    kind: str  # "file", "http", "websocket", or "other"
    port: int | None = None  # the container port the transport listens on
    detail: str = ""  # the input path, or the WebSocket channel
    agent: str = "records"  # "records" (Omega, AD), "multimodal" (TVA, MGA), "conversation" (Fusion)


def blueprint_transport(document: dict) -> Transport | None:
    """The transport the blueprint's connectors name, or None when a connector names no `kind` —
    a platform blueprint, which the builder's `agent_runtime check` will refuse. Every source and
    sink connector picks its implementation by `(format, kind)`, so each needs a `kind`."""
    connectors = list(document.get("connectors", {}).values())
    if not connectors:
        return Transport("other")
    if any("kind" not in (c.get("config") or {}) for c in connectors):
        return None
    keys = {c.get("key") for c in connectors}
    agent = (
        "conversation" if "ConversationSource" in keys
        else "multimodal" if "MultiModalSource" in keys
        else "records"
    )
    source = next(
        (c.get("config") or {} for c in connectors if str(c.get("key", "")).endswith("Source")), {}
    )
    kind = source.get("kind")

    def port(default: int) -> int:
        return int(str(source.get("bind", f"0.0.0.0:{default}")).rsplit(":", 1)[1])

    if kind == "file":
        return Transport("file", detail=(source.get("inputs") or ["/data/input.csv"])[0], agent=agent)
    if kind == "http":
        return Transport("http", port=port(9093), agent=agent)
    if kind == "websocket":
        return Transport("websocket", port=port(9092), detail=source.get("channel", "default"), agent=agent)
    return Transport("other", agent=agent)


def read_transport(session: requests.Session, base: str, blueprint_id: str) -> Transport | None:
    blueprint = api(session, base, "GET", f"/api/agents/blueprints/{blueprint_id}").json()
    return blueprint_transport(blueprint["document"])


def sessions_config(transport: Transport, config_dir: Path, out: Path) -> Path | None:
    """For a sensor agent served over http, write `<out>/config.yaml`: the image's own config plus
    `sessions: {enabled: true}`, to mount over /app/config.yaml. Sessions let one running image
    serve other `values` (e.g. another window_size) per session; the default session still answers
    a request that names none. The image is not changed."""
    own = config_dir / "config.yaml"
    if transport.kind != "http" or transport.agent != "records" or not own.exists():
        return None
    text = own.read_text()
    if "sessions:" not in text:
        text = text.rstrip("\n") + "\nsessions: {enabled: true}\n"
    if "connectors:" not in text:
        # an http-minimal image names no protocols: turn on both routes the clients use
        text += (
            "connectors:\n"
            "  source: {protocols: [atai-direct-query, atai-records]}\n"
            "  sink: {protocols: [atai-direct-query, atai-records]}\n"
        )
    dest = out / "config.yaml"
    dest.write_text(text)
    return dest


def print_run_instructions(
    image: str,
    key_path: Path | None,
    recipient: str,
    config_dir: Path,
    arch: str,
    transport: Transport,
    flavor: str = "wolfi",
    sessions_file: Path | None = None,
) -> None:
    """The command for this image's transport. The key is an env var at run time, never baked in:
    an image carrying its own key would be a file that decrypts itself."""
    if flavor.startswith("wolfi-cuda"):
        native = "needs an NVIDIA GPU host; on a Mac it cannot use a GPU"
    else:
        native = "runs natively on Apple Silicon" if arch == "arm64" else "needs qemu/binfmt on an ARM host"
    key_file = key_path or f"<your private key file for {recipient}>"
    ports = "-p 9091:9091" + (f" -p {transport.port}:{transport.port}" if transport.port else "")
    # A CUDA image sees the GPU only when Docker passes it through (NVIDIA Container Toolkit).
    gpus = "--gpus all " if flavor.startswith("wolfi-cuda") else ""
    # Jetson (JetPack 7) refuses --gpus ("use the NVIDIA Container Runtime"), and its driver
    # library is mounted only when the devices are asked for by environment. The image is the same:
    # the flags depend on the device, so both are printed below.
    # The image runs as uid 65532; on Linux it can write the mounted folder only as the host user.
    mount = '  --user "$(id -u):$(id -g)" -v "$PWD/data:/data" \\\n' if transport.kind == "file" else ""
    if sessions_file:
        mount = f'  -v "$PWD/{sessions_file}:/app/config.yaml:ro" \\\n'

    print(f"\n--- running it  ({arch}, {flavor}, {native}; transport: {transport.kind}) ---")
    if gpus:
        print("# on a Jetson (Thor), replace --gpus all with: --runtime nvidia -e NVIDIA_VISIBLE_DEVICES=all")
    if transport.kind == "file":
        print(
            f"mkdir -p data && cp <your input> data/{Path(transport.detail).name}"
            f"      # the image reads {transport.detail}"
        )
    print(
        f"docker run -d --name edge-agent {gpus}{ports} \\\n"
        f"{mount}"
        f'  -e {ENV_ASSET_KEY}="$(grep AGE-SECRET-KEY {key_file})" \\\n'
        f"  {image}"
    )
    print("\ncurl -s localhost:9091/readyz                       # /healthz and /readyz — NOT /health")
    print("curl -s localhost:9091/metrics | grep agent_state   # 0 = idle, 1 = loaded, 2 = running, 3 = stopped")
    if transport.kind == "file":
        print("cat data/output.jsonl                               # one line per window, once it is stopped (3)")
    elif transport.kind == "http" and transport.agent == "conversation":
        print(
            f"curl -s localhost:{transport.port}/v1/chat/completions -H 'Content-Type: application/json' \\\n"
            """  -d '{"model": "edge", "messages": [{"role": "user", "content": "Hello"}]}'"""
            "      # OpenAI-compatible; /v0.5/query too"
        )
    elif transport.kind == "http" and transport.agent == "multimodal":
        print(f"POST a /v0.5/query body (video + text events) to http://localhost:{transport.port}/v0.5/query")
    elif transport.kind == "http":
        print(
            f"python clients/http_query.py <your.csv> --url http://localhost:{transport.port} "
            "--window <window_size>            # POST /records; --path /v0.5/query for positional"
        )
        if sessions_file:
            print(
                f"# sessions are on ({sessions_file}): open one with its own window, then send to it\n"
                "AGENT=$(curl -s localhost:9091/agents/instances | python3 -c 'import json,sys; print(json.load(sys.stdin)[\"data\"][0][\"id\"])')\n"
                "curl -s -X POST localhost:9091/agents/instances/$AGENT/sessions -H 'Content-Type: application/json' "
                """-d '{"values": {"window_size": 256, "step_size": 256}}'      # -> {"id": "ses_…", …}\n"""
                f"python clients/http_query.py <your.csv> --url http://localhost:{transport.port} --window <rows per request> --session ses_…"
            )
    elif transport.kind == "websocket" and transport.agent == "multimodal":
        print(f"connect to ws://localhost:{transport.port}/ws/{transport.detail}: send a paired video + text, receive the result")
    elif transport.kind == "websocket":
        print(
            f"python clients/ws_stream.py <your.csv> --url ws://localhost:{transport.port} "
            f"--channel {transport.detail}      # rows in, results out"
        )
    print("docker rm -f edge-agent")
    print("\nIf a port is taken, map another host port (-p 9391:9091) and pass it to curl / --url.")
    print(f"The image's own config.yaml and manifest are in {config_dir}.")
    print(f"Without {ENV_ASSET_KEY} the agent does not load (/readyz answers 503).")


# --- main -----------------------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--blueprint", help="blp_ id of the blueprint to build (must be in a project)")
    source.add_argument("--package-id", help="resume an existing build; reuses the key in --out")
    parser.add_argument(
        "--recipient",
        help="build for an age public key you already have (age1…) instead of minting a new keypair",
    )
    parser.add_argument("--arch", default="arm64", choices=["arm64", "amd64"])
    parser.add_argument("--flavor", default="wolfi", choices=FLAVORS, help="runtime; wolfi = CPU")
    parser.add_argument("--out", type=Path, default=Path("./delivery"))
    parser.add_argument("--name", default="edge-delivery")
    parser.add_argument("--description", default="Edge delivery, built on the platform")
    parser.add_argument("--poll-seconds", type=int, default=15)
    parser.add_argument("--timeout-minutes", type=int, default=90)
    parser.add_argument("--skip-verify", action="store_true", help="do not docker load the result")
    parser.add_argument(
        "--no-download",
        action="store_true",
        help="stop once the package is ready: report the image's size and sha256 without downloading "
        "it (for a large GPU image you will download on the device itself, with --package-id)",
    )
    parser.add_argument(
        "--link",
        action="store_true",
        help="with --package-id: print a fresh 20-minute download link for the image (JSON: url, "
        "filename, sha256, num_bytes) and stop, so a device can download it without the API key",
    )
    args = parser.parse_args()

    # ATAI_API_ENDPOINT (…/api) is the spelling in this project's .env.prod.
    base = os.environ.get("ATAI_API_URL") or os.environ.get("ATAI_API_ENDPOINT", "").removesuffix("/api")
    api_key = os.environ.get("ATAI_API_KEY")
    if not base or not api_key:
        raise SystemExit("set ATAI_API_URL (or ATAI_API_ENDPOINT) and ATAI_API_KEY")

    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {api_key}"
    if args.link:
        if not args.package_id:
            raise SystemExit("--link needs --package-id")
        a = read_artifact(session, base, args.package_id)
        print(json.dumps({"url": a.ref, "filename": a.filename, "sha256": a.sha256, "num_bytes": a.num_bytes}))
        return

    print(f"endpoint: {base}")
    args.out.mkdir(parents=True, exist_ok=True)

    key_path: Path | None
    if args.package_id:
        if args.recipient:
            recipient, key_path = given_recipient(args.recipient, args.out), None
        else:
            recipient, key_path = existing_key(args.out)
        package_id = args.package_id
        existing = api(session, base, "GET", f"/api/agents/packages/{package_id}").json()
        check_recipient(existing, recipient)
        blueprint_id = existing["blueprints"][0]["blueprint_id"]
        transport = read_transport(session, base, blueprint_id) or Transport("other")
    else:
        # The blueprint first: one whose connectors name no `kind` cannot pass the builder's
        # check, so refuse it here rather than after a build.
        blueprint_id = args.blueprint
        found = read_transport(session, base, blueprint_id)
        if found is None:
            raise SystemExit(
                f"{blueprint_id}'s connectors name no `kind` (a platform blueprint: the platform's "
                "runner fills it in per session), so the edge build would fail at "
                "`agent_runtime check`. Register an edge copy first:\n"
                f"  python3 make_edge_blueprint.py --source {blueprint_id} --key <new key> "
                "[--transport file|http|websocket]"
            )
        transport = found
        # Keys next — no point starting a build we could not open.
        if args.recipient:
            recipient, key_path = given_recipient(args.recipient, args.out), None
        else:
            recipient, key_path = mint_keypair(args.out)
        package_id = create_package(
            session,
            base,
            blueprint_id=args.blueprint,
            arch=args.arch,
            flavor=args.flavor,
            recipient=recipient,
            name=args.name,
            description=args.description,
        )["id"]

    package = wait_for_build(
        session, base, package_id, poll_seconds=args.poll_seconds, timeout_minutes=args.timeout_minutes
    )
    print(f"ready: {package_id}")

    if args.no_download:
        artifact = read_artifact(session, base, package_id)
        print(
            f"image: {artifact.filename}  {(artifact.num_bytes or 0) / 1e9:.1f} GB  sha256 {artifact.sha256}\n"
            f"not downloaded (--no-download). To download (on the laptop or the device), with this --out directory's key:\n"
            f"  python3 build_edge_image.py --package-id {package_id} --out {args.out}"
        )
        return

    # A link minted before the build finished would be long expired — read it fresh.
    archive = download(lambda: read_artifact(session, base, package_id), args.out)

    if args.skip_verify or shutil.which("docker") is None:
        print("skipping image verification (no docker, or --skip-verify)")
        print(f"\npackage {package_id}   archive {archive}")
        return

    image = load_image(archive)
    print(f"loaded {image}")
    config_dir = args.out / "config"
    verify_and_export(image, recipient, config_dir)
    sessions_file = sessions_config(transport, config_dir, args.out)
    if sessions_file:
        print(f"  sessions config -> {sessions_file}  (the image's config.yaml + sessions: {{enabled: true}})")
    # The transport was read before the build: the API connection may be long closed by now.
    print_run_instructions(
        image,
        key_path,
        recipient,
        config_dir,
        package["target"].get("arch", args.arch),
        transport,
        package["target"].get("flavor", args.flavor),
        sessions_file,
    )
    print(f"\npackage {package_id}   archive {archive}   image {image}")
    # DELETE removes the row AND the stored object; refused (409) while a deployment holds it.
    print(f"clean up with: DELETE /api/agents/packages/{package_id}")


if __name__ == "__main__":
    main()
