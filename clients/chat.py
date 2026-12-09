"""One OpenAI-style chat request to an edge Fusion model: text, plus an image or a video.

  python clients/chat.py --url http://localhost:9093 "Hello"
  python clients/chat.py --image data/frame.jpg "What is on the bench?"
  python clients/chat.py --video /media/clip.mp4 "Describe each step."            # a path the container can open
  python clients/chat.py --video data/clip.mp4 --inline "Describe each step."     # sent as base64 in the request
  python clients/chat.py --think "Plan the steps, then answer."                     # let the model reason first

The model reasons before it answers (a <think> block), which is slow and counts against max_tokens:
an image description took 62 s and ran out at 1024 tokens with it, 7 s and 260 tokens without. So
reasoning is off by default: "/no_think" as a system message and at the end of the prompt (the
runtime ignores chat_template_kwargs and refuses reasoning_effort). Either one alone failed a case:
at the end of the prompt only, a video answer looped until it ran out of tokens. The model still
reasons on some text questions; that part of the reply is hidden. --think turns reasoning on, with
4096 tokens, and shows it.

A path is read by the container, so it must be under its `allowed_media_roots` (chat.sh mounts
data/ at /media and allows it). --inline sends the file itself, so the request grows by ~4/3 of
the file: raise `max_request_body_bytes` (default 2 MiB) for anything but a small image.
"""
import argparse, base64, json, mimetypes, re, sys, time
import requests

p = argparse.ArgumentParser()
p.add_argument("prompt")
p.add_argument("--url", default="http://localhost:9093")
p.add_argument("--image")
p.add_argument("--video")
p.add_argument("--inline", action="store_true", help="send the media as a base64 data: URI")
p.add_argument("--think", action="store_true", help="let the model reason before it answers")
p.add_argument("--max-tokens", type=int, help="default 1024, or 4096 with --think")
p.add_argument("--timeout", type=float, default=600)
a = p.parse_args()

max_tokens = a.max_tokens or (4096 if a.think else 1024)
content = [{"type": "text", "text": a.prompt if a.think else a.prompt + " /no_think"}]
system = [] if a.think else [{"role": "system", "content": "/no_think"}]
for kind, path in (("image", a.image), ("video", a.video)):
    if not path:
        continue
    url = path
    if a.inline:
        mime = mimetypes.guess_type(path)[0] or f"{kind}/octet-stream"
        url = f"data:{mime};base64," + base64.b64encode(open(path, "rb").read()).decode()
    content.append({"type": f"{kind}_url", f"{kind}_url": {"url": url}})

body = {"model": "edge", "max_tokens": max_tokens,
        "messages": system + [{"role": "user", "content": content}]}
data = json.dumps(body).encode()
t0 = time.time()
r = requests.post(a.url.rstrip("/") + "/v1/chat/completions", data=data, timeout=a.timeout,
                  headers={"Content-Type": "application/json"})
ms = int((time.time() - t0) * 1000)
if r.status_code != 200:
    print(f"HTTP {r.status_code} after {ms} ms ({len(data) / 1e6:.1f} MB request): {r.text[:600]}")
    sys.exit(1)
d = r.json()
u = d.get("usage") or {}
print(f"{ms} ms  ({len(data) / 1e6:.2f} MB request; tokens in {u.get('prompt_tokens')}, out {u.get('completion_tokens')})")
text = d["choices"][0]["message"]["content"]
m = re.match(r"\s*<think>(.*?)</think>", text, re.S)
if m and not a.think:
    if m.group(1).strip():
        print(f"(the model reasoned anyway: {len(m.group(1).strip())} characters, hidden; --think shows it)")
    text = text[m.end():]
print(text.strip())
if d["choices"][0].get("finish_reason") == "length":
    print(f"(cut off at {max_tokens} tokens: raise --max-tokens)")
