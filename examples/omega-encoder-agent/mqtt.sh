#!/usr/bin/env bash
# MQTT: rows published to a topic, a message per window published back. A local Mosquitto broker
# stands in for the site's; at a site, put its address in the configs instead.
# Packet limits: rows in up to 64 KiB (max_incoming_packet_size), results out up to 4 MiB
# (max_outgoing_packet_size; the default 256 KiB is too small for a result with many embeddings,
# e.g. an Anomaly Discovery Agent's 66 fields, ~280 KB a window).
#   a  the built window                                  one container
#   b  window W1 (values:)                                one container
#   c  the built window, W1 and W2 from one publish       one container
#      (sessions, a client id and results topic each)
. "$(dirname "$0")/common.sh"
NET=$NAME-mqtt; BROKER=$NAME-broker
MQ="format: mqtt, kind: broker, broker: $BROKER, qos: 1, encoding: json"
docker rm -f $NAME-mqtt $NAME-results $BROKER >/dev/null 2>&1; docker network rm $NET >/dev/null 2>&1
docker network create $NET >/dev/null
docker run -d --name $BROKER --network $NET eclipse-mosquitto:2.0.20 mosquitto -c /mosquitto-no-auth.conf >/dev/null
python3 -c "import csv,json; [print(json.dumps({'timestamp': round(float(r.pop('timestamp'))*1000), **{k: float(v) for k,v in r.items()}})) for r in csv.DictReader(open('data/input.csv'))]" > rows.jsonl
publish_and_count() {  # expected total; waits for it, then prints "<count> <topic>" lines
  docker rm -f $NAME-results >/dev/null 2>&1
  docker run -d --name $NAME-results --network $NET eclipse-mosquitto:2.0.20 \
    mosquitto_sub -h $BROKER -t 'edge/results/#' -q 1 -v >/dev/null
  sleep 2
  docker run --rm -i --network $NET eclipse-mosquitto:2.0.20 \
    mosquitto_pub -h $BROKER -t edge/rows -q 1 -l < rows.jsonl
  got_all() { [ "$(docker logs $NAME-results 2>/dev/null | wc -l)" -ge "$1" ] && echo ok; }
  wait_until got_all "$1" >&2
  docker logs $NAME-results | cut -d' ' -f1 | sort | uniq -c | awk '{print $1, $2}'
}
single() {  # tag, window, step, expect
  cat > mqtt-$1.yaml <<Y
blueprint: $BP
$(vals $2 $3)
connectors:
  source: {$MQ, client_id: $NAME-in, topic: edge/rows, max_incoming_packet_size: 65536}
  sink: {$MQ, client_id: $NAME-out, topic: edge/results/$1, max_outgoing_packet_size: 4194304}
Y
  run_agent $NAME-mqtt mqtt-$1.yaml --network $NET -p $ADMIN_PORT:9091
  wait_ready || exit 1   # rows published before the agent subscribes are lost
  expect "$4" "$(publish_and_count "${4%% *}" | tr '\n' ' ')"
}
want a && { case_ "a  built window ($BUILT_WINDOW)"; single built $BUILT_WINDOW $BUILT_STEP "$(nwin $BUILT_WINDOW $BUILT_STEP) message(s)"; }
want b && { case_ "b  window $W1 (values:)"; single w$W1 $W1 $W1 "$(nwin $W1) message(s)"; }
if want c; then
  case_ "c  the built window, $W1 and $W2 from one publish, a session each"
  cat > mqtt-sessions.yaml <<Y
agents:
  - blueprint: $BP
    sessions: {enabled: true}
    $(vals $BUILT_WINDOW $BUILT_STEP)
    connectors:
      source: {$MQ, client_id: $NAME-in, topic: edge/rows, max_incoming_packet_size: 65536}
      sink: {$MQ, client_id: $NAME-out, topic: edge/results/default, max_outgoing_packet_size: 4194304}
    connector_variants:
      own-topic:
        source: {$MQ, client_id: "$NAME-in-\${session.id}", topic: edge/rows, max_incoming_packet_size: 65536}
        sink: {$MQ, client_id: "$NAME-out-\${session.id}", topic: "edge/results/\${session.id}", max_outgoing_packet_size: 4194304}
Y
  run_agent $NAME-mqtt mqtt-sessions.yaml --network $NET -p $ADMIN_PORT:9091
  wait_ready || exit 1
  SA=$(open_session $W1 $W1 own-topic); SB=$(open_session $W2 $W2 own-topic)
  echo "   sessions: $SA ($W1), $SB ($W2)"
  echo "   expect     $(nwin $BUILT_WINDOW $BUILT_STEP) default, $(nwin $W1) $SA, $(nwin $W2) $SB"
  publish_and_count $(( $(nwin $BUILT_WINDOW $BUILT_STEP) + $(nwin $W1) + $(nwin $W2) )) | sed 's/^/   got        /'
fi
docker rm -f $NAME-mqtt $NAME-results $BROKER >/dev/null 2>&1; docker network rm $NET >/dev/null 2>&1
