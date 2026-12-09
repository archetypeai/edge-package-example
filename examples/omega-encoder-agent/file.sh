#!/usr/bin/env bash
# file: one CSV in, one JSONL out; the run stops when the file is read, so no sessions.
#   a  the built window                   one container
#   b  window W1 (values:)                one container
#   c  windows W1 and W2                  two containers at once
. "$(dirname "$0")/common.sh"
start() {  # tag, window, step
  local D=file-$1
  mkdir -p $D/data && cp data/input.csv $D/data/ && rm -f $D/data/output.jsonl
  cat > $D/config.yaml <<Y
blueprint: $BP
values: {window_size: $2, step_size: $3$XV}
connectors:
  source: {format: csv, kind: file, inputs: [/data/input.csv]}
  sink: {format: jsonl, kind: file, path: /data/output.jsonl}
Y
  run_agent $NAME-file-$1 $D/config.yaml --user "$(id -u):$(id -g)" -v "$PWD/$D/data:/data"
}
count() { [ -f file-$1/data/output.jsonl ] && wc -l < file-$1/data/output.jsonl | tr -d ' ' || echo 0; }
want a && start built $BUILT_WINDOW $BUILT_STEP
{ want b || want c; } && start w$W1 $W1 $W1
want c && start w$W2 $W2 $W2
all_done() {  # ok once every started run has written all its windows
  { want a && [ "$(count built)" -lt "$(nwin $BUILT_WINDOW $BUILT_STEP)" ]; } && return
  { { want b || want c; } && [ "$(count w$W1)" -lt "$(nwin $W1)" ]; } && return
  { want c && [ "$(count w$W2)" -lt "$(nwin $W2)" ]; } && return
  echo ok
}
echo "waiting for the runs (up to ${WAIT_MAX}s)"; wait_until all_done
want a && { case_ "a  built window ($BUILT_WINDOW)"; expect "$(nwin $BUILT_WINDOW $BUILT_STEP) window(s)" "$(count built)"
  docker logs $NAME-file-built 2>&1 | grep -oE "runs on (GPU|CPU)( \\([a-z]+\\))?" | head -1 | sed 's/^/   /'
  [ -s file-built/data/output.jsonl ] && python3 -c "import json; r=json.loads(open('file-built/data/output.jsonl').readline()); e=sorted(k for k,v in r.items() if isinstance(v,list)); print('   fields:', ', '.join(k for k in sorted(r) if k not in e) + (f'; {len(e)} embeddings, e.g. {e[0]}[0] = {r[e[0]][0]}' if e else '; no embeddings'))"; }
want b && { case_ "b  window $W1 (values:)"; expect "$(nwin $W1) window(s)" "$(count w$W1)"; }
want c && { case_ "c  windows $W1 and $W2, two containers"; expect "$(nwin $W1) and $(nwin $W2)" "$(count w$W1) and $(count w$W2)"; }
docker rm -f $NAME-file-built $NAME-file-w$W1 $NAME-file-w$W2 >/dev/null 2>&1
