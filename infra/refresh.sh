#!/usr/bin/env sh
# Runs the reconciling sweeps in order (ADR 0028) and stops at the first that fails, naming the
# step and the season; the sweep itself names the sessions. Every step reads the seasons as of one
# instant taken at the start: the index of a season in progress is cut at the hour (ADR 0006), so
# a transform that started in a later hour than its ingest would not find what the ingest stored.
#
# Usage: refresh.sh CLI [FIRST_SEASON]
#   CLI           the command that runs the backend's CLI, word-split
#   FIRST_SEASON  sweep every season from it to the season in progress; without it, only the
#                 season in progress (the season of the latest settled Grand Prix)
set -eu

cli="$1"
first_season="${2:-}"
as_of="$(date -u +%Y-%m-%dT%H:%M:%S+00:00)"
started_s="$(date +%s)"

log() {
  echo "refresh: $*"
}

run_step() {
  name="$1"
  shift
  log "$name started"
  if $cli "$@"; then
    log "$name succeeded"
  else
    code=$?
    log "$name failed with exit $code"
    exit "$code"
  fi
}

log "as of $as_of"
if lookup="$($cli season-in-progress --as-of "$as_of")"; then
  :
else
  code=$?
  log "season-in-progress failed with exit $code"
  exit "$code"
fi
in_progress="$(echo "$lookup" | tail -n 1)"
case "$in_progress" in
  [12][0-9][0-9][0-9]) ;;
  *)
    log "season-in-progress printed '$in_progress', not a season"
    exit 1
    ;;
esac
log "the season in progress is $in_progress"

seasons="$(seq "${first_season:-$in_progress}" "$in_progress")"
for season in $seasons; do
  run_step "ingest $season" season --year "$season" --as-of "$as_of"
  run_step "transform $season" transform --year "$season" --as-of "$as_of"
done
# Every loaded season, not only those swept: a new CALIBRATION_VERSION reaches the earlier
# seasons too, and a race whose fingerprint did not change costs nothing (issue #93). It runs
# before the regulations, which fail on a season the manifest does not list yet.
run_step "calibrate" calibrate
for season in $seasons; do
  run_step "ingest-rules $season" rules --year "$season"
  run_step "embed $season" embed --year "$season"
done
run_step "ingest-telemetry" telemetry --as-of "$as_of"

log "done: seasons ${first_season:-$in_progress} to $in_progress in $(($(date +%s) - started_s)) s"
