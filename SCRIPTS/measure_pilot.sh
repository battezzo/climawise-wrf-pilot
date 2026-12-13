#!/usr/bin/env bash
set -euo pipefail
metrics="$RUNNER_TEMP/wrf-pilot-metrics.txt"
samples="$RUNNER_TEMP/wrf-pilot-memory.tsv"
start=$(date +%s)
(
    while :; do
        awk '/^MemTotal:/{total=$2} /^MemAvailable:/{available=$2} END{print total-available}' /proc/meminfo
        sleep 5
    done
) > "$samples" &
monitor=$!
trap 'kill "$monitor" 2>/dev/null || true' EXIT

bash "$(dirname -- "$0")/run_daily.sh" "$1"
finish=$(date +%s)
kill "$monitor" 2>/dev/null || true
wait "$monitor" 2>/dev/null || true
trap - EXIT
logs="$CW_PUBLISH_ROOT/$CW_DOMAIN/${CW_FORECAST_HOURS}h/$1/LOGS"
{
    printf 'Rodada ICON UTC: %s\n' "$1"
    printf 'Tempo real da preparação e integração (s): %s\n' "$((finish-start))"
    awk '$1>max{max=$1} END{printf "Pico amostrado de memória indisponível na VM (MiB): %.0f\n",max/1024}' "$samples"
    for stage in real-full wrf-full; do
        printf '\n%s\n' "$stage"
        grep -E 'Elapsed \(wall clock\)|Maximum resident set size' "$logs/$stage.log"
    done
} | tee "$metrics"
if [[ -n ${GITHUB_STEP_SUMMARY:-} ]]; then cat "$metrics" >> "$GITHUB_STEP_SUMMARY"; fi
