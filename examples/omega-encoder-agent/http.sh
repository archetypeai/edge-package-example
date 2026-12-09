#!/usr/bin/env bash
# http: the whole CSV in one request, a record per window back; the model stays loaded.
#   a  the built window                                  one container
#   b  window W1 (values:)                                one container
#   c  windows W2 and W1 per request (sessions)           one container
#   d  window W1, step W1/2: overlapping (a session)      one container
. "$(dirname "$0")/common.sh"
URL=http://localhost:$HTTP_PORT
records() { $PY clients/http_query.py data/input.csv --url $URL --window $ROWS "$@" | grep -oE '[0-9]+ ms  [0-9]+ record'; }
config() {  # file, extra yaml line
  cat > $1 <<Y
blueprint: $BP
$2
connectors:
  source: {protocols: [atai-direct-query, atai-records]}
  sink: {protocols: [atai-direct-query, atai-records]}
Y
}
if want a || want c || want d; then
  SESS="sessions: {enabled: true}"
  [ -n "$EXTRA_VALUES" ] && SESS="$SESS"$'\n'"values: {$EXTRA_VALUES}"
  config http.yaml "$SESS"
  run_agent $NAME-http http.yaml -p $ADMIN_PORT:9091 -p $HTTP_PORT:9093
  wait_ready || exit 1
  records > /dev/null                                     # warm-up (a GPU compiles on first use)
  want a && { case_ "a  built window ($BUILT_WINDOW)"; expect "$(nwin $BUILT_WINDOW $BUILT_STEP) record(s)" "$(records)"; }
  want c && { case_ "c  sessions, a window per request"
    SA=$(open_session $W2 $W2); SB=$(open_session $W1 $W1)
    expect "$(nwin $W2) record(s)" "$(records --session $SA)   (session $SA, $W2)"
    expect "$(nwin $W1) record(s)" "$(records --session $SB)   (session $SB, $W1)"; }
  want d && { case_ "d  window $W1, step $((W1 / 2)): overlapping windows (a session)"
    S=$(open_session $W1 $((W1 / 2))); expect "$(nwin $W1 $((W1 / 2))) record(s)" "$(records --session $S)"; }
fi
if want b; then
  case_ "b  window $W1 (values:), one container"
  config http-w$W1.yaml "values: {window_size: $W1, step_size: $W1$XV}"
  run_agent $NAME-http http-w$W1.yaml -p $ADMIN_PORT:9091 -p $HTTP_PORT:9093
  wait_ready || exit 1
  records > /dev/null
  expect "$(nwin $W1) record(s)" "$(records)"
fi
docker rm -f $NAME-http >/dev/null 2>&1
