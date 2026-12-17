#!/usr/bin/env bash
# Start both demo processes with an ephemeral shared secret. No real data sources.
set -euo pipefail
cd "$(dirname "$0")"
jar=semantic-runtime/target/semantic-runtime-2.0.0-SNAPSHOT.jar
if [[ ! -f "$jar" ]]; then
  (cd semantic-runtime && mvn package)
fi
port=${HUB_DEMO_JAVA_PORT:-18091}
[[ $port =~ ^[0-9]{2,5}$ ]] || exit 2
export HUB_BRIDGE_URL="http://127.0.0.1:$port"
HUB_BRIDGE_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(40))')
export HUB_BRIDGE_KEY
unset HUB_V2_SOURCES HUB_V2_CATALOG HUB_USERS HUB_SESSION_KEY
export HUB_DATABASE="${HUB_DATABASE:-runtime/query-demo.sqlite3}" HUB_HOST=127.0.0.1
SERVER_PORT="$port" SERVER_ADDRESS=127.0.0.1 HUB_V2_DEMO=true \
 HUB_V2_TOKEN="$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')" \
 java -jar "$jar" &
executor=$!
web=""
cleanup() {
  kill -TERM "$executor" ${web:+"$web"} 2>/dev/null || true
  wait || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
for i in {1..100}; do
  kill -0 "$executor" 2>/dev/null || exit 1
  if [[ $(curl -s -o /dev/null --max-time 1 -w '%{http_code}' "$HUB_BRIDGE_URL/v2/metrics") == 401 ]]; then
    bash run.sh --demo &
    web=$!
    wait -n "$web" "$executor"
    exit $?
  fi
  sleep .3
done
echo 'Java 服务未能按时启动，请检查 JDK、端口和启动日志。' >&2
exit 1
