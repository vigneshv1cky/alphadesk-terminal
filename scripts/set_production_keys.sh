#!/usr/bin/env bash
# Move the live service's vendor keys into the server's settings and LOCK the
# website out of changing them (2026-12-12: "lets stop changing the keys in
# live app"). Run it yourself, on your own machine. It never prints a key, and
# nothing runs until it has shown every command and you type yes.
#
# What it does, in order, against the project and service named in
# scripts/deploy.env (the same file deploy.sh reads):
#   1. For each key it can find, create a Secret Manager secret (if there is
#      none) and add the value as a new version. Values go through standard
#      input, never through a command line or the screen.
#   2. Let the service's runtime account read those secrets (and nothing else).
#   3. Update the service: ADD the secrets as settings, and set
#      ALPHADESK_KEYS_FROM_SETTINGS=on and ALPHADESK_SOURCES_ON. Only those
#      entries are added or updated; every other setting is left as it is.
#
# Where the keys come from: FMP_API_KEY, FINNHUB_API_KEY, POLYGON_API_KEY and
# ALPHAVANTAGE_API_KEY from the main checkout's .env (read as text, never
# run); the Alpaca key and secret from that file too if present, otherwise
# asked for here with hidden input. Anything not found is skipped.
#
# ORDER MATTERS: deploy a build that has the locked mode first (scripts/deploy.sh),
# or the new settings do nothing. To undo, run with --unlock: the lock setting is
# set to off and the Account page edits keys again.
#
# Usage:  scripts/set_production_keys.sh              show the plan, ask, apply
#         scripts/set_production_keys.sh --print-only show the plan and stop
#         scripts/set_production_keys.sh --unlock     turn the lock off
#         scripts/set_production_keys.sh --plain-env  no Secret Manager: set the keys as plain
#                                                     environment variables on the service. They
#                                                     are then readable in the Cloud Run console
#                                                     by anyone with access to the project, and
#                                                     the values ride on one gcloud command line
#                                                     (this machine only, while it runs).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/.." && pwd)"
# .env is git-ignored, so a worktree has none: read the main checkout's.
common="$(git -C "$here" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
[[ -n "$common" ]] && envroot="$(dirname "$common")" || envroot="$root"
# shellcheck disable=SC1091
[[ -f "$here/deploy.env" ]] && source "$here/deploy.env"
ACCOUNT="${DEPLOY_ACCOUNT:?set DEPLOY_ACCOUNT (or scripts/deploy.env)}"
PROJECT="${DEPLOY_PROJECT:?set DEPLOY_PROJECT (or scripts/deploy.env)}"
REGION="${DEPLOY_REGION:-us-east4}"
SERVICE="${DEPLOY_SERVICE:-alphadesk}"
SOURCES_ON="${SOURCES_ON:-tradingview,finviz,websearch,pagereader}"
G=(gcloud --account "$ACCOUNT" --project "$PROJECT")

mode="apply"; plain=0
for arg in "$@"; do
  case "$arg" in
    --print-only) mode="print" ;;
    --unlock) mode="unlock" ;;
    --plain-env) plain=1 ;;
    *) echo "usage: $0 [--print-only|--unlock|--plain-env]" >&2; exit 2 ;;
  esac
done

if [[ "$mode" == "unlock" ]]; then
  echo "This turns the lock OFF on $SERVICE ($PROJECT, $REGION, as $ACCOUNT):"
  echo "  gcloud run services update $SERVICE --region $REGION --update-env-vars ALPHADESK_KEYS_FROM_SETTINGS=off"
  read -r -p "Type yes to run it: " ok; [[ "$ok" == "yes" ]] || { echo "not run"; exit 1; }
  "${G[@]}" run services update "$SERVICE" --region "$REGION" --update-env-vars ALPHADESK_KEYS_FROM_SETTINGS=off
  exit 0
fi

# ── find the values (held in memory only; bash 3.2 on a Mac has no associative
#    arrays, so each value lives in a variable named V_<SETTING>) ─────────────
names=()
read_env() {          # read one NAME=value from the project .env as text, never run it
  local name="$1" line
  [[ -f "$envroot/.env" ]] || return 1
  line="$(grep -E "^[[:space:]]*${name}=" "$envroot/.env" | tail -1 || true)"
  [[ -n "$line" ]] || return 1
  line="${line#*=}"; line="${line%\"}"; line="${line#\"}"; line="${line%\'}"; line="${line#\'}"
  [[ -n "$line" ]] || return 1
  printf '%s' "$line"
}
keep() { printf -v "V_$1" '%s' "$2"; names+=("$1"); }
val() { local var="V_$1"; printf '%s' "${!var}"; }
for name in FMP_API_KEY FINNHUB_API_KEY POLYGON_API_KEY ALPHAVANTAGE_API_KEY ALPACA_API_KEY ALPACA_SECRET_KEY ALPHADESK_AI_API_KEY TAVILY_API_KEY; do
  if v="$(read_env "$name")"; then keep "$name" "$v"; fi
done
have() { local n; for n in ${names[@]+"${names[@]}"}; do [[ "$n" == "$1" ]] && return 0; done; return 1; }
if ! have ALPACA_API_KEY; then
  read -r -s -p "Alpaca API key id (hidden, Enter to skip): " v; echo
  if [[ -n "$v" ]]; then
    keep ALPACA_API_KEY "$v"
    read -r -s -p "Alpaca API secret (hidden): " v; echo
    [[ -n "$v" ]] || { echo "an Alpaca key needs its secret" >&2; exit 1; }
    keep ALPACA_SECRET_KEY "$v"
  fi
fi
if have ALPACA_API_KEY && ! have ALPACA_SECRET_KEY; then echo "an Alpaca key needs its secret" >&2; exit 1; fi
((${#names[@]})) || { echo "no key found: nothing to do" >&2; exit 1; }

secret_name() { printf 'alphadesk-%s' "$(printf '%s' "$1" | tr 'A-Z_' 'a-z-')"; }
IFS=$'\n' names=($(printf '%s\n' "${names[@]}" | sort)); unset IFS

# ── the plan ────────────────────────────────────────────────────────────────
if ((plain)); then
  for n in "${names[@]}"; do
    case "$(val "$n")" in *@*) echo "$n contains an @, which this mode uses as a separator: use Secret Manager" >&2; exit 1 ;; esac
  done
  pairs=""; for n in "${names[@]}"; do pairs+="${pairs:+@}$n=<value>"; done
  settings="ALPHADESK_KEYS_FROM_SETTINGS=on@ALPHADESK_SOURCES_ON=$SOURCES_ON"
  echo
  echo "PLAN, PLAIN ENVIRONMENT VARIABLES (project $PROJECT, service $SERVICE in $REGION, as $ACCOUNT)"
  echo "Settings found (values are never shown): ${names[*]}"
  echo "ONE update of the service, adding only these (all other settings untouched):"
  echo "  gcloud run services update $SERVICE --region $REGION \\"
  echo "    --update-env-vars '^@^$pairs@$settings'"
  echo "No Secret Manager. The values become environment variables of the service: visible in the Cloud"
  echo "Run console and the service's configuration to anyone with access to the project."
  echo "Free sources switched on by the setting: $SOURCES_ON  (others: yahoo, nasdaq, social; add them with"
  echo "SOURCES_ON=... $0 --plain-env). At the next start EVERY other key or switch stored on the live"
  echo "site is REMOVED, including a key not listed above."
  echo "This starts a new revision. After it, the website refuses every key and source change;"
  echo "the Account page shows them read-only. To undo:  $0 --unlock"
  echo
  [[ "$mode" == "print" ]] && exit 0
  read -r -p "Type yes to run it: " ok; [[ "$ok" == "yes" ]] || { echo "not run"; exit 1; }
  real=""; for n in "${names[@]}"; do real+="${real:+@}$n=$(val "$n")"; done
  "${G[@]}" run services update "$SERVICE" --region "$REGION" --update-env-vars "^@^$real@$settings"
  echo
  echo "Done. Check the Account page: it should say keys and sources are set in the server's settings."
  exit 0
fi
sa="$("${G[@]}" run services describe "$SERVICE" --region "$REGION" --format='value(spec.template.spec.serviceAccountName)')"
if [[ -z "$sa" ]]; then
  num="$("${G[@]}" projects describe "$PROJECT" --format='value(projectNumber)')"
  sa="${num}-compute@developer.gserviceaccount.com"
fi
updates=""; for n in "${names[@]}"; do updates+="${updates:+,}$n=$(secret_name "$n"):latest"; done

echo
echo "PLAN  (project $PROJECT, service $SERVICE in $REGION, as $ACCOUNT; runtime account $sa)"
echo "Settings found (values are never shown): ${names[*]}"
for n in "${names[@]}"; do
  echo "  secret $(secret_name "$n"): create if missing, add this value as a new version, let $sa read it"
done
echo "Then ONE update of the service, adding only these (all other settings untouched):"
echo "  gcloud run services update $SERVICE --region $REGION \\"
echo "    --update-secrets $updates \\"
echo "    --update-env-vars '^@^ALPHADESK_KEYS_FROM_SETTINGS=on@ALPHADESK_SOURCES_ON=$SOURCES_ON'"
echo "Free sources switched on by the setting: $SOURCES_ON  (others: yahoo, nasdaq, social; add them with"
echo "SOURCES_ON=... $0). At the next start EVERY other key or switch stored on the live site is REMOVED,"
echo "including a key not listed above (the Alpaca key is listed only if it was found or typed here)."
echo "This starts a new revision. After it, the website refuses every key and source change;"
echo "the Account page shows them read-only. To undo:  $0 --unlock"
echo
[[ "$mode" == "print" ]] && exit 0
read -r -p "Type yes to run all of it: " ok; [[ "$ok" == "yes" ]] || { echo "not run"; exit 1; }

# ── apply ───────────────────────────────────────────────────────────────────
for n in "${names[@]}"; do
  s="$(secret_name "$n")"
  if ! "${G[@]}" secrets describe "$s" >/dev/null 2>&1; then
    "${G[@]}" secrets create "$s" --replication-policy=automatic >/dev/null
  fi
  val "$n" | "${G[@]}" secrets versions add "$s" --data-file=- >/dev/null
  "${G[@]}" secrets add-iam-policy-binding "$s" --member "serviceAccount:$sa" \
      --role roles/secretmanager.secretAccessor >/dev/null
  echo "  $s: stored"
done
"${G[@]}" run services update "$SERVICE" --region "$REGION" \
    --update-secrets "$updates" \
    --update-env-vars "^@^ALPHADESK_KEYS_FROM_SETTINGS=on@ALPHADESK_SOURCES_ON=$SOURCES_ON"
echo
echo "Done. Check the Account page: it should say keys and sources are set in the server's settings."
