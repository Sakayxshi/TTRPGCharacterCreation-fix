#!/usr/bin/env bash
# Tests for the website's backend (backend/app.py), from outside, like a browser.
#
#   docker compose up -d --wait
#   bash tests/backend_tests.sh            # default: http://127.0.0.1:8080
#
# Checks that the API passes on what MariaDB decides: every request runs on
# a MariaDB connection opened as the logged-in user, so a user gets exactly
# what the views and procedures allow, and the website files never include
# the SQL or the .env file. Needs curl. Exit code 0 only if all pass.

set -u
BASE="${BASE:-http://127.0.0.1:${WEB_PORT:-8080}}"
JAR_DIR="$(mktemp -d)"
trap 'rm -rf "$JAR_DIR"' EXIT
PASS=0; FAIL=0

check() {  # check DESCRIPTION EXPECTED-PATTERN ACTUAL
  if printf '%s' "$3" | grep -Eq -- "$2"; then
    PASS=$((PASS + 1)); printf 'PASS  %s\n' "$1"
  else
    FAIL=$((FAIL + 1)); printf 'FAIL  %s\n      got: %s\n' "$1" "$(printf '%s' "$3" | head -c 200)"
  fi
}

# status_first: turn curl's "<body>\n<status>" into "<status> <body on one line>"
status_first() {
  local resp status
  resp="$(cat)"
  status="${resp##*$'\n'}"
  printf '%s %s' "$status" "$(printf '%s' "${resp%$'\n'*}" | tr -d '\n')"
}

# api USER METHOD PATH [JSON]  - prints "<status> <body>"
api() {
  local jar="$JAR_DIR/$1" method="$2" path="$3" data="${4:-}"
  if [ -n "$data" ]; then
    curl -s -b "$jar" -c "$jar" -X "$method" -H 'Content-Type: application/json' -d "$data" \
      -w '\n%{http_code}' "$BASE/api$path"
  else
    curl -s -b "$jar" -c "$jar" -X "$method" -w '\n%{http_code}' "$BASE/api$path"
  fi | status_first
}

login() { api "$1" POST /login "{\"username\":\"$1\",\"password\":\"$2\"}"; }

echo "Backend at $BASE"
echo

check "not logged in: /api/me is null"           '^200 null'                 "$(api nobody GET /me)"
check "not logged in: reading games is refused"  '^401'                      "$(api nobody GET /sessions)"
check "wrong password is refused"               '^401 .*Wrong username or password' "$(login player_ciri wrong-password-1)"
check "Ciri logs in"                            '^200 .*player_ciri'         "$(login player_ciri demo-ciri-2026)"
check "the session cookie is HttpOnly and SameSite=Strict" 'HttpOnly.*SameSite=Strict|SameSite=Strict.*HttpOnly' \
  "$(curl -s -D - -o /dev/null -H 'Content-Type: application/json' -d '{"username":"player_ciri","password":"demo-ciri-2026"}' "$BASE/api/login" | tr -d '\r' | grep -i '^set-cookie')"
check "Ciri sees her 3 games"                   '^200 .*KMR7Q2.*NC2020.*CHGNYT' "$(api player_ciri GET /sessions)"
check "Ciri gets her own full sheet"            '^200 .*"stat_int"'          "$(api player_ciri GET /characters/1)"
check "Ciri gets no full sheet for Lambert"     '^200 null'                  "$(api player_ciri GET /characters/2)"
check "Ciri gets Lambert's public card"         '^200 .*"owner": ?"player_lambert"' "$(api player_ciri GET /characters/2/public)"
check "Lambert can't read Ciri's private backstory" '^200 .*"lore": ?null'   "$(login player_lambert demo-lambert-2026 >/dev/null; api player_lambert GET /characters/1/public)"
check "the GM gets every full sheet"            '^200 .*"stat_int"'          "$(login gm_vesemir demo-vesemir-2026 >/dev/null; api gm_vesemir GET /characters/2)"
check "Zoltan sees no games"                    '^200 \[\]'                  "$(login outsider_zoltan demo-zoltan-2026 >/dev/null; api outsider_zoltan GET /sessions)"
check "Zoltan sees no characters in a game he isn't in" '^200 \[\]'          "$(api outsider_zoltan GET /sessions/1/characters)"
check "a procedure's rule comes back as its message" '^400 .*already joined' "$(api player_ciri POST /sessions/join '{"code":"KMR7Q2"}')"
check "the GM can't join his own game"          '^400 .*GM'                  "$(api gm_vesemir POST /sessions/join '{"code":"KMR7Q2"}')"
check "changing someone else's character is refused" '^400 .*Not your character' "$(api player_ciri POST /characters/2/lore-visible '{"visible":false}')"
check "a write from another website is refused" '^403 .*Cross-site'          "$(curl -s -b "$JAR_DIR/player_ciri" -H 'Content-Type: application/json' -H 'Origin: https://evil.example' -d '{"code":"KMR7Q2"}' -w '\n%{http_code}' "$BASE/api/sessions/join" | status_first)"
check "a write that isn't JSON is refused"      '^415'                       "$(curl -s -b "$JAR_DIR/player_ciri" -d 'code=KMR7Q2' -w '\n%{http_code}' "$BASE/api/sessions/join" | status_first)"

NEW="web_$RANDOM$RANDOM"
check "sign-up creates a MariaDB account and logs in" "^200 .*$NEW"          "$(api "$NEW" POST /signup "{\"username\":\"$NEW\",\"password\":\"a-long-password\"}")"
check "the new user sees itself"                "^200 .*$NEW"               "$(api "$NEW" GET /me)"
check "a bad username is refused by register_user" '^400 .*3-32'           "$(api x POST /signup '{"username":"Bad Name!","password":"a-long-password"}')"
check "a taken username is refused"             '^400 .*taken'               "$(api y POST /signup '{"username":"player_ciri","password":"a-long-password"}')"
check "logging out ends the session"            '^401'                       "$(api "$NEW" POST /logout >/dev/null; api "$NEW" GET /sessions)"

for f in sql/03_accounts.sql .env docker-compose.yml backend/app.py tests/security_tests.sh README.md; do
  check "the website doesn't serve $f"          '^404'                       "$(curl -s -o /dev/null -w '%{http_code}' "$BASE/$f")"
done
check "the pages are served"                    '^200'                       "$(curl -s -o /dev/null -w '%{http_code}' "$BASE/lobby.html")"
check "pages carry a Content-Security-Policy"   "default-src 'self'"         "$(curl -s -D - -o /dev/null "$BASE/" | tr -d '\r' | grep -i '^content-security-policy')"

echo
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
