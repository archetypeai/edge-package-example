"""Find or create the project an agent's edge blueprints and packages go in, and print its id.

    python3 edge_project.py "Omega Encoder"        # -> prj_… of "Edge Package - Omega Encoder"

One project per agent, named "Edge Package - <agent>", so each agent's packages show in their own
Packages tab and the projects sort together. Projects are private to their creator, so everyone
gets their own set; the name is the same everywhere, the id differs per user and environment.
Reads ATAI_API_KEY and ATAI_API_ENDPOINT (build.sh loads them from .env.<env>).
"""
import os, sys
import requests

PREFIX = "Edge Package - "

agent = " ".join(sys.argv[1:]).strip()
if not agent:
    raise SystemExit('name the agent: python3 edge_project.py "Omega Encoder"')
name = PREFIX + agent
base = os.environ["ATAI_API_ENDPOINT"].removesuffix("/").removesuffix("/api")
s = requests.Session()
s.headers["Authorization"] = "Bearer " + os.environ["ATAI_API_KEY"]

cursor = None
while True:
    params = {"limit": 100, **({"cursor": cursor} if cursor else {})}
    r = s.get(f"{base}/api/projects", params=params, timeout=60)
    r.raise_for_status()
    d = r.json()
    for p in d["data"]:
        if p["name"] == name:
            print(p["id"])
            sys.exit(0)
    cursor = d.get("next_cursor")
    if not d.get("has_more") or not cursor:
        break

r = s.post(f"{base}/api/projects", timeout=60, json={
    "name": name,
    "description": f"Edge packages of the {agent} agent, from archetypeai/edge-package-example"})
if r.status_code >= 300:
    raise SystemExit(f"creating project {name!r} failed: HTTP {r.status_code} {r.text[:300]}")
print(f"created project {name!r}", file=sys.stderr)
print(r.json()["id"])
