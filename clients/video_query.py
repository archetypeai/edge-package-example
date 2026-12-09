"""One request to an edge video agent: a procedure video in, its steps out.

  MGA (Manual Generation Agent): a manual of the video
    python clients/video_query.py --video /media/clip.mp4                   # a path the container opens
    python clients/video_query.py --video data/clip.mp4 --inline            # sent as base64 in the request
  TVA (Task Verification Agent): each step of an SOP checked against the video
    python clients/video_query.py --video /media/clip.mp4 --sop data/sop.txt
  Either, against the platform's answer for the same video:
    ... --reference data/reference.json --out answer.json

The body is the platform's serving query (`{"query", "file_ids"}`, as the example repos'
sweep_serve.py send it), to `/records`, which answers with named columns, the step text included
(the run.sh scripts enable it with `protocols: [atai-direct-query, atai-records]`).
`/v0.5/query` answers positionally and drops the text columns: only the times come back. The query is the SOP for TVA (one step per line). For
MGA the blueprint holds the prompt; `--prompt` sends another. A path must be under the container's `allowed_media_roots`; --inline grows the request by
~4/3 of the video, so raise `max_request_body_bytes` (default 2 MiB).
"""
import argparse, base64, json, sys, time
import requests

p = argparse.ArgumentParser()
p.add_argument("--video", required=True)
p.add_argument("--inline", action="store_true", help="send the video as base64 in the request")
p.add_argument("--prompt", default="", help="the query text (MGA; default: empty, the blueprint's prompt)")
p.add_argument("--sop", help="TVA: a text file with the procedure, one step per line, sent as the query")
p.add_argument("--url", default="http://localhost:9093")
p.add_argument("--path", default="/records", choices=["/records", "/v0.5/query"])
p.add_argument("--reference", help="a manual to compare against (the platform's, for the same video)")
p.add_argument("--out", help="save the answer here")
p.add_argument("--timeout", type=float, default=1800)
a = p.parse_args()

ref = "base64:" + base64.b64encode(open(a.video, "rb").read()).decode() if a.inline else a.video
query = a.prompt
if a.sop:
    query = "\n".join(l.strip() for l in open(a.sop) if l.strip() and not l.lstrip().startswith("#")) + "\n"
data = json.dumps({"model": "tv" if a.sop else "mga", "query": query, "file_ids": [ref]}).encode()
t0 = time.time()
r = requests.post(a.url.rstrip("/") + a.path, data=data, timeout=a.timeout,
                  headers={"Content-Type": "application/json"})
s = time.time() - t0
if r.status_code != 200:
    print(f"HTTP {r.status_code} after {s:.1f} s ({len(data) / 1e6:.2f} MB request): {r.text[:800]}")
    sys.exit(1)
d = r.json()
if a.out:
    json.dump(d, open(a.out, "w"), indent=1)


def steps(x):
    """The list of steps, wherever the answer keeps it."""
    if isinstance(x, list) and x and isinstance(x[0], dict) and ("instruction" in x[0] or "status" in x[0]):
        return x
    for v in (x.values() if isinstance(x, dict) else x if isinstance(x, list) else []):
        found = steps(v)
        if found:
            return found
    return None


got = steps(d)
print(f"{s:.1f} s  ({len(data) / 1e6:.2f} MB request)")
if not got:
    print("no steps found in the answer:", json.dumps(d)[:800])
    sys.exit(1)
want = (steps(json.load(open(a.reference))) or []) if a.reference else []
for i, x in enumerate(got):
    when = f"[{x.get('timestamp_start')}-{x.get('timestamp_end')} s]"
    if "status" in x:    # TVA: a verdict per SOP step
        ref = f"  (platform: {want[i]['status']})" if i < len(want) else ""
        print(f"  step {x.get('step')}: {x['status']}{ref} {when} {x.get('reason', '')}")
    else:                # MGA: an instruction per step
        print(f"  {x.get('step')}. {when} {x.get('instruction')}")
if a.reference:
    if "status" in got[0]:
        same = sum(1 for g, w in zip(got, want) if g.get("status") == w.get("status"))
        print(f"{same} of {len(want)} verdicts match the platform's for this video")
    else:
        print(f"{len(got)} steps; the platform's manual for this video has {len(want)}")
