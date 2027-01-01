#!/bin/sh
# Exercise the deployment images together without publishing ports or reaching a provider.
set -eu
cd "$(dirname "$0")"

image() {
    awk -v name="$1" '$1 == "-" && $2 == "name:" { container=$3 }
        $1 == "image:" && container == name && $2 ~ /@sha256:/ { print $2; exit }' deployment.yaml
}

app=
proxy=
tests=
wire=
cleanup() {
    trap '' HUP INT TERM
    for id in $tests $app $wire $proxy; do
        docker rm -f -v "$id" >/dev/null || echo "Could not remove container $id" >&2
    done
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

# Never inherit real credentials. The database and logs live only in this run.
BIFROST_ADMIN_USERNAME=offline
BIFROST_ADMIN_PASSWORD=$(openssl rand -hex 20)
BIFROST_ENCRYPTION_KEY=$(openssl rand -hex 16)
BIFROST_KEY_PLANS=sk-bf-$(openssl rand -hex 24)
BIFROST_KEY_OPENROUTER=sk-bf-$(openssl rand -hex 24)
export BIFROST_ADMIN_USERNAME BIFROST_ADMIN_PASSWORD BIFROST_ENCRYPTION_KEY
export BIFROST_KEY_PLANS BIFROST_KEY_OPENROUTER

# Create and start separately, so a container that fails to start is still removed.
create() {
    docker create --platform linux/amd64 --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --tmpfs /tmp "$@"
}

# Exercise the production nginx config against a receipt-only upstream first.
# All containers share this loopback-only namespace. The two upstreams take
# turns binding 8081, so the proxy and its upstream address stay identical.
proxy=$(create --network none --memory 128m \
    -v "$PWD/nginx.conf:/etc/gateway/nginx.conf:ro" \
    -v "$PWD/native-headers.conf:/etc/gateway/native-headers.conf:ro" "$(image proxy)" \
    -c /etc/gateway/nginx.conf -e /dev/stderr -g 'daemon off;')
docker start "$proxy" >/dev/null
wire=$(create --init --network "container:$proxy" --memory 128m \
    -v "$PWD/test_proxy.py:/test_proxy.py:ro" "$(image budget-metrics)" \
    -I -u /test_proxy.py NativeWireTest)
docker start -a "$wire" &
wait "$!"
test "$(docker wait "$wire")" = 0

# Leave the image default in effect if the manifest omits the override.
app_log_level=$(sed -n 's/^ *- {name: LOG_LEVEL, value: \([a-z]*\)}$/\1/p' deployment.yaml)
set --
if [ -n "$app_log_level" ]; then set -- -e "LOG_LEVEL=$app_log_level"; fi
app=$(create --network "container:$proxy" --memory 1g --user 1000:1000 \
    --tmpfs /app/data:uid=1000,gid=1000,mode=0700 \
    --tmpfs /app/logs:uid=1000,gid=1000,mode=0700 \
    -v "$PWD/config.json:/app/data/config.json:ro" -v "$PWD/catalog:/app/catalog:ro" \
    -e APP_HOST=127.0.0.1 -e APP_PORT=8081 "$@" \
    -e BIFROST_ADMIN_USERNAME -e BIFROST_ADMIN_PASSWORD -e BIFROST_ENCRYPTION_KEY \
    -e BIFROST_KEY_PLANS -e BIFROST_KEY_OPENROUTER "$(image bifrost)")
docker start "$app" >/dev/null
tests=$(create --init --network "container:$proxy" --memory 128m \
    -e BIFROST_ADMIN_USERNAME -e BIFROST_ADMIN_PASSWORD \
    -e BIFROST_KEY_PLANS \
    -v "$PWD/test_proxy.py:/test_proxy.py:ro" "$(image budget-metrics)" -I -u /test_proxy.py)
# wait, unlike a foreground command, lets a signal run the cleanup at once.
docker start -a "$tests" &
wait "$!"
test "$(docker wait "$tests")" = 0

# Read both streams from this disposable run. Keep log lines out of test output.
app_logs=$(docker logs "$app" 2>&1)
proxy_logs=$(docker logs "$proxy" 2>&1)
case "$app_logs $proxy_logs" in
    *'/ws?ticket='*|*'/ws?token='*|*offline-native-log-probe*)
        echo "Proxy or Bifrost logged a dashboard query or native request marker" >&2
        exit 1 ;;
esac
case "$app_logs" in
    *'websocket upgrade error:'*) ;;
    *) echo "Expected Bifrost upgrade ERROR diagnostic was missing" >&2; exit 1 ;;
esac
