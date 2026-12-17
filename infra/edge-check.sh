#!/usr/bin/env sh
# Checks the edge of a running stack against ADR 0016, ADR 0017, ADR 0019, ADR 0020, ADR 0022 and
# ADR 0027: request ids, error shape, limits, security headers, caching, fonts, the answers' stream
# and whose X-Forwarded-For nginx believes, through nginx. The bursts run last, since each leaves
# the address throttled for a moment; the simulator's and the answers' run first, too small to
# reach the API's zone.
set -eu

base="$1"
logs="$2"
nginx_config="$3"
answer_timeout="$4"
network="$5"
# Caddy's address on the stack's network in the production stack, empty in the local one.
caddy="${6:-}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
curl_image=curlimages/curl:8.17.0
failures=0
client_id="client-chosen-$$-$(date +%s)"

fail() {
  echo "FAIL: $1"
  failures=$((failures + 1))
}

# Writes the headers to $work/headers and the body to $work/body; prints the status.
fetch() {
  curl --silent --output "$work/body" --dump-header "$work/headers" --write-out '%{http_code}' "$@"
}

header() {
  grep -i "^$1:" "$work/headers" | cut -d' ' -f2- | tr -d '\r'
}

expect_status() {
  [ "$1" = "$2" ] || fail "$3: status $1, expected $2"
}

expect_request_id() {
  ids="$(grep -ci '^x-request-id:' "$work/headers" || true)"
  [ "$ids" = "1" ] || fail "$1: $ids X-Request-ID headers, expected 1"
  header x-request-id | grep -qE '^[0-9a-f]{32}$' || fail "$1: X-Request-ID is not nginx's id"
}

expect_error_body() {
  id="$(header x-request-id)"
  body="$(cat "$work/body")"
  header content-type | grep -q '^application/json' || fail "$2: body is not JSON"
  echo "$body" | grep -q "\"code\":\"$1\"" || fail "$2: code is not $1 in $body"
  echo "$body" | grep -q "\"request_id\":\"$id\"" || fail "$2: request_id is not the header's id"
}

expect_security_headers() {
  for name in Content-Security-Policy X-Content-Type-Options Referrer-Policy X-Frame-Options \
    Cross-Origin-Opener-Policy Permissions-Policy; do
    [ -n "$(header "$name")" ] || fail "$1: no $name header"
  done
  [ "$(header content-security-policy)" = "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'" ] \
    || fail "$1: Content-Security-Policy is $(header content-security-policy)"
  header server | grep -q '[0-9]' && fail "$1: Server header shows the version $(header server)"
  return 0
}

status="$(fetch --header "X-Request-ID: $client_id" "$base/api/health")"
expect_status "$status" 200 "health"
expect_request_id "health"
expect_security_headers "health"
[ -z "$(header cache-control)" ] || fail "health: the edge set Cache-Control $(header cache-control)"
health_id="$(header x-request-id)"
sleep 1
eval "$logs" | grep -q "\"request_id\": *\"$health_id\"" \
  || fail "health: the backend did not log nginx's id $health_id"
eval "$logs" | grep -q "$client_id" && fail "health: the client's id reached the backend"

status="$(fetch "$base/")"
expect_status "$status" 200 "screen"
expect_request_id "screen"
expect_security_headers "screen"
[ "$(header cache-control)" = "no-cache" ] || fail "screen: Cache-Control is $(header cache-control)"
grep -q 'https\?://' "$work/body" && fail "screen: index.html loads from another origin"
asset="$(grep -o '/assets/[^"]*\.js' "$work/body" | head -n 1)"
styles="$(grep -o '/assets/[^"]*\.css' "$work/body" | head -n 1)"
[ -n "$styles" ] || fail "screen: index.html links no stylesheet"

status="$(fetch "$base$asset")"
expect_status "$status" 200 "asset $asset"
expect_security_headers "asset"
[ "$(header cache-control)" = "public, max-age=31536000, immutable" ] \
  || fail "asset: Cache-Control is $(header cache-control)"

# The fonts come from the build, under the policy's 'self' (ADR 0020).
status="$(fetch "$base$styles")"
expect_status "$status" 200 "styles $styles"
grep -q 'url(data:' "$work/body" && fail "styles: an asset is inlined as a data: URI"
grep -qE 'url\(.?(https?:)?//|@import' "$work/body" && fail "styles: they load from another origin"
font="$(grep -o '/assets/[^)]*\.woff2' "$work/body" | head -n 1)"

if [ -z "$font" ]; then
  fail "styles: no font from the build"
else
  status="$(fetch "$base$font")"
  expect_status "$status" 200 "font $font"
  expect_security_headers "font"
  [ "$(header content-type)" = "font/woff2" ] || fail "font: Content-Type is $(header content-type)"
  [ "$(header cache-control)" = "public, max-age=31536000, immutable" ] \
    || fail "font: Cache-Control is $(header cache-control)"
fi

status="$(fetch "$base/assets/no-such-build.js")"
expect_status "$status" 404 "missing asset"
[ -z "$(header cache-control)" ] || fail "missing asset: Cache-Control is $(header cache-control)"

status="$(fetch "$base/api/no-such-route")"
expect_status "$status" 404 "unknown route"
expect_request_id "unknown route"
expect_error_body route_not_found "unknown route"

head -c 9000 /dev/zero | tr '\0' 'a' >"$work/large"
status="$(fetch --header 'Content-Type: application/json' --data-binary "@$work/large" \
  "$base/api/replays")"
expect_status "$status" 413 "large body"
expect_request_id "large body"
expect_error_body payload_too_large "large body"
expect_security_headers "large body"

# An answer cannot stream here without model credits, so its location is read from the running
# nginx's configuration.
answers="$(eval "$nginx_config" | sed -n '\|location = /api/answers {|,/}/p')"
answer_timeout_s="$(eval "$answer_timeout" | tr -d '\r')"
read_timeout_s="$(echo "$answers" | sed -n 's/^ *proxy_read_timeout \([0-9]*\)s;$/\1/p')"
[ -n "$answers" ] || fail "answers: nginx has no location for /api/answers"
echo "$answers" | grep -q '^ *proxy_buffering off;$' || fail "answers: the stream is buffered"
awk -v read="$read_timeout_s" -v answer="$answer_timeout_s" \
  'BEGIN { exit !(read != "" && answer != "" && read + 0 > answer + 0) }' \
  || fail "answers: read timeout '$read_timeout_s' s is not above the answer's '$answer_timeout_s' s"

# Sends one POST $2/api/answers per X-Forwarded-For value in $3..., in order, from a container on
# the stack's network at the address $1 (any free one when empty); prints each status. The body
# fails validation, so no answer is asked; the answers' zone (burst 2) limits the fourth request
# of an address within ten seconds.
answers_from() {
  address="$1"
  target="$2"
  shift 2
  separator=""
  for forwarded_for in "$@"; do
    printf '%burl = "%s/api/answers"\nsilent\noutput = "/dev/null"\n' "$separator" "$target"
    printf 'write-out = "%%{http_code}\\n"\ndata = "{}"\n'
    printf 'header = "Content-Type: application/json"\nheader = "X-Forwarded-For: %s"\n' \
      "$forwarded_for"
    separator="next\n"
  done | docker run --rm -i --network "$network" ${address:+--ip "$address"} "$curl_image" \
    --config - | tr -d '\r' | tr '\n' ' '
}

# Fresh documentation addresses (RFC 3849), so a rerun does not start throttled.
visitor() {
  echo "2001:db8::$(od -An -N4 -tx2 /dev/urandom | tr -s ' ' ':' | sed 's/^://')"
}

caddy_address="$(eval "$nginx_config" | sed -n 's/^set_real_ip_from \(.*\);$/\1/p')"
echo "$caddy_address" | grep -qE '^[0-9]{1,3}(\.[0-9]{1,3}){3}$' \
  || fail "real_ip: nginx believes '$caddy_address', expected one address"
eval "$nginx_config" | grep -q '^real_ip_header X-Forwarded-For;$' \
  || fail "real_ip: nginx does not read X-Forwarded-For"

# Statuses $1 are three requests of one visitor, three of another, then the first one's fourth:
# only that one is limited.
expect_visitors_apart() {
  echo "$1" | grep -qE '^([0-9]{3} ){6}' || fail "real_ip: the visitors' requests got '$1'"
  echo "$1" | cut -d' ' -f1-6 | grep -q 429 \
    && fail "real_ip: two visitors behind Caddy share a limit: $1"
  [ "$(echo "$1" | cut -d' ' -f7)" = "429" ] \
    || fail "real_ip: a visitor behind Caddy was not limited on its own: $1"
}

if [ -z "$caddy" ]; then
  # No Caddy here, so a container stands in for it at its address.
  first="$(visitor)"
  second="$(visitor)"
  expect_visitors_apart "$(answers_from "$caddy_address" http://frontend:8080 \
    "$first" "$first" "$first" "$second" "$second" "$second" "$first")"
else
  # Two visitors at fixed addresses above the drawn range, each forging a fresh X-Forwarded-For
  # that Caddy must replace.
  first="10.89.0.$(($(od -An -N1 -tu1 /dev/urandom) % 61 + 128))"
  second="10.89.0.$(($(od -An -N1 -tu1 /dev/urandom) % 61 + 189))"
  expect_visitors_apart "$(answers_from "$first" "$caddy" "$(visitor)" "$(visitor)" "$(visitor)")\
$(answers_from "$second" "$caddy" "$(visitor)" "$(visitor)" "$(visitor)")\
$(answers_from "$first" "$caddy" "$(visitor)")"
fi
statuses="$(answers_from "" http://frontend:8080 "$(visitor)" "$(visitor)" "$(visitor)" "$(visitor)")"
echo "$statuses" | grep -q 429 \
  || fail "real_ip: X-Forwarded-For from an address that is not Caddy's was believed: $statuses"

# Sends $3 requests to $2 at once, with the body $4 when there is one, and checks the first
# that was rate limited; $1 names the burst.
burst() {
  rm -f "$work"/burst*
  i=0
  while [ "$i" -lt "$3" ]; do
    [ "$i" -eq 0 ] || echo next >>"$work/burst"
    printf 'url = "%s%s"\noutput = "burst-%s"\ndump-header = "burst-%s.headers"\n' \
      "$base" "$2" "$i" "$i" >>"$work/burst"
    printf 'silent\nwrite-out = "%%{http_code} %%{filename_effective}\\n"\n' >>"$work/burst"
    if [ -n "${4:-}" ]; then
      printf 'header = "Content-Type: application/json"\ndata = "%s"\n' "$4" >>"$work/burst"
    fi
    i=$((i + 1))
  done
  # Relative outputs, run from $work: a Windows curl does not map a POSIX path inside a config
  # file.
  (cd "$work" && curl --parallel --parallel-max 50 --config burst >statuses)
  limited="$(grep '^429 ' "$work/statuses" | head -n 1 | cut -d' ' -f2)"
  if [ -z "$limited" ]; then
    fail "$1: no request was rate limited"
  else
    cp "$work/$limited" "$work/body"
    cp "$work/$limited.headers" "$work/headers"
    expect_request_id "$1"
    expect_error_body rate_limited "$1"
    expect_security_headers "$1"
  fi
}

# Escaped for a curl config file; any body will do, since nginx limits before the API reads it.
simulation='{\"session_key\": 1, \"strategies\": []}'
burst "simulations burst" /api/simulations 20 "$simulation"
sleep 1
burst "answers burst" /api/answers 6 '{\"question\": \"edge\"}'
sleep 1
burst "api burst" /api/health 150

if [ "$failures" -gt 0 ]; then
  echo "$failures edge checks failed"
  exit 1
fi
echo "edge checks passed"
