#!/usr/bin/env bash
# websocket: rows streamed in at the sensor's rate (100 Hz), a result pushed back per window.
#   a  the built window                                  one container
#   b  window W1 (values:)                                one container
#   c  two sensors at once, at W1 and W2 (sessions,       one container
#      a channel each)
. "$(dirname "$0")/common.sh"
WSC="format: json, kind: websocket"
stream() { $PY clients/ws_stream.py data/input.csv --url ws://localhost:$WS_PORT --rate 100 --linger $WAIT_MAX "$@"; }
single() {  # case, window, step, expect
  cat > ws-w$2.yaml <<Y
blueprint: $BP
values: {window_size: $2, step_size: $3$XV}
connectors:
  source: {$WSC, channel: default}
  sink: {$WSC, channel: default}
Y
  run_agent $NAME-ws ws-w$2.yaml -p $ADMIN_PORT:9091 -p $WS_PORT:9092
  wait_ready || exit 1
  expect "$4" "$(stream --expect ${4%% *} | grep 'result(s)')"
}
want a && { case_ "a  built window ($BUILT_WINDOW)"; single a $BUILT_WINDOW $BUILT_STEP "$(nwin $BUILT_WINDOW $BUILT_STEP) result(s)"; }
want b && { case_ "b  window $W1 (values:)"; single b $W1 $W1 "$(nwin $W1) result(s)"; }
if want c; then
  case_ "c  two sensors at once ($W1 and $W2), a session and channel each"
  cat > ws-sessions.yaml <<Y
agents:
  - blueprint: $BP
    sessions: {enabled: true}
    values: {window_size: $BUILT_WINDOW, step_size: $BUILT_STEP$XV}
    connectors:
      source: {$WSC, channel: default}
      sink: {$WSC, channel: default}
    connector_variants:
      own-channel:
        source: {$WSC, channel: "feed/\${session.id}"}
        sink: {$WSC, channel: "feed/\${session.id}"}
Y
  run_agent $NAME-ws ws-sessions.yaml -p $ADMIN_PORT:9091 -p $WS_PORT:9092
  wait_ready || exit 1
  SA=$(open_session $W1 $W1 own-channel); SB=$(open_session $W2 $W2 own-channel)
  stream --expect $(nwin $W1) --channel feed/$SA > sensor-a.log 2>&1 &
  stream --expect $(nwin $W2) --channel feed/$SB > sensor-b.log 2>&1 &
  wait
  expect "$(nwin $W1) result(s)" "$(grep 'result(s)' sensor-a.log)   (sensor A, $W1)"
  expect "$(nwin $W2) result(s)" "$(grep 'result(s)' sensor-b.log)   (sensor B, $W2)"
  expect "0 dropped" "$(curl -s localhost:$ADMIN_PORT/metrics | grep 'message_overflow_drops_total.*source' | awk '{s+=$2} END {print s+0}')"
fi
docker rm -f $NAME-ws >/dev/null 2>&1
