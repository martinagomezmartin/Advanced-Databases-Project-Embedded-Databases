#!/usr/bin/env bash
set -euo pipefail

# Campaign settings. Keep all workload settings here; direct Compose runs retain their own defaults.
ENGINES=(sqlite duckdb duckdb-sqlite)
BENCHMARKS=(tpcc tpch ch)
CH_MODES=(oltp olap mixed)
TPCC_SCALES=(1 2 4 8)
TPCH_SCALES=(0.01 0.1 1)
CH_SCALES=(1 2 4 8)

OLTP_CLIENTS=(1 2 4 8)
OLAP_CLIENTS=1
OLTP_RATE=unlimited
OLAP_RATE=unlimited
TPCC_WEIGHTS=45,43,4,4,4
CH_QUERY_WEIGHTS=3,2,3,2,5,5,5,5,5,5,5,5,5,5,5,5,5,5,5,5,5,5
TPCH_QUERY_WEIGHTS=equal
TPCH_COMPLETE=1
RETRY_ATTEMPTS=1

REPETITIONS=3
WARMUP=15
DURATION=60
SEED=42
QUICK_WARMUP=1
QUICK_DURATION=3
QUICK_OLTP_CLIENTS=1
QUICK_TPCC_SCALE=1
QUICK_TPCH_SCALE=0.01
QUICK_CH_SCALE=1

CPUS=2
MEMORY=4g
OUTPUT_DIR=${OUTPUT_DIR:-benchmark-data}
BUILD_IMAGES=${BUILD_IMAGES:-1}
BUILD_ON_RESUME=${BUILD_ON_RESUME:-0}
GENERATE_PLOTS=${GENERATE_PLOTS:-1}

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
command=${1:-standard}
if [[ $# -gt 1 ]]; then command=help; fi
case "$command" in
  standard|quick|check|tpcc|tpch|ch|dry-run|resume|analysis) ;;
  *) echo "Usage: $0 [standard|check|quick|tpcc|tpch|ch|dry-run|resume|analysis]" >&2; exit 2 ;;
esac
for option in "$BUILD_IMAGES" "$BUILD_ON_RESUME" "$GENERATE_PLOTS"; do
  [[ "$option" == 0 || "$option" == 1 ]] || { echo "Execution switches require 0 or 1" >&2; exit 2; }
done
if [[ "$OUTPUT_DIR" != /* ]]; then OUTPUT_DIR="$repo/$OUTPUT_DIR"; fi

if [[ "$command" != resume && "$command" != analysis ]]; then
  settings=$(mktemp)
  trap 'rm -f -- "$settings"' EXIT
  python3 - "$command" "${ENGINES[*]}" "${BENCHMARKS[*]}" "${CH_MODES[*]}" \
    "${TPCC_SCALES[*]}" "${TPCH_SCALES[*]}" "${CH_SCALES[*]}" \
    "${OLTP_CLIENTS[*]}" "$QUICK_OLTP_CLIENTS" "$OLAP_CLIENTS" "$OLTP_RATE" "$OLAP_RATE" \
    "$TPCC_WEIGHTS" "$CH_QUERY_WEIGHTS" "$TPCH_QUERY_WEIGHTS" "$TPCH_COMPLETE" "$RETRY_ATTEMPTS" \
    "$REPETITIONS" "$WARMUP" "$DURATION" "$SEED" "$QUICK_WARMUP" "$QUICK_DURATION" \
    "$QUICK_TPCC_SCALE" "$QUICK_TPCH_SCALE" "$QUICK_CH_SCALE" > "$settings" <<'PY'
import json
import sys

(command, engines, benchmarks, modes, tpcc, tpch, ch, oltp_clients, quick_clients, olap_clients,
 oltp_rate, olap_rate, tpcc_weights, query_weights, tpch_weights, tpch_complete, retries, reps,
 warmup, duration, seed, quick_warmup, quick_duration, quick_tpcc, quick_tpch,
 quick_ch) = sys.argv[1:]
selected = benchmarks.split()
if command in {"tpcc", "tpch", "ch"}:
    if command not in selected:
        sys.exit(f"{command} is disabled in BENCHMARKS")
    selected = [command]
if tpch_complete not in ("0", "1"):
    sys.exit("TPC-H complete execution requires a 0 or 1 setting")
clients = [int(value) for value in oltp_clients.split()]
if not clients:
    sys.exit("Select at least one OLTP client count")
scales = {"tpcc": tpcc.split(), "tpch": tpch.split(), "ch": ch.split()}
if command in {"quick", "check"}:
    reps, warmup, duration = 1, quick_warmup, quick_duration
    clients = [int(quick_clients)]
    scales = {"tpcc": [quick_tpcc], "tpch": [quick_tpch], "ch": [quick_ch]}
for benchmark in selected:
    if benchmark not in scales or not scales[benchmark] or (benchmark == "ch" and not modes.split()):
        sys.exit(f"Invalid benchmark, scale list, or CH mode list: {benchmark}")
configurations = [
    dict(engine=engine, benchmark=benchmark, workload=mode, oltp_clients=client_count,
         tpch_complete=(benchmark == "tpch" and tpch_complete == "1"),
         scale=(float if benchmark == "tpch" else int)(scale))
    for engine in engines.split() for benchmark in selected for scale in scales[benchmark]
    for mode in (modes.split() if benchmark == "ch" else ["olap" if benchmark == "tpch" else "oltp"])
    for client_count in (clients if mode in ("oltp", "mixed") else [1])
]
defaults = dict(olap_clients=int(olap_clients),
                oltp_rate=oltp_rate, olap_rate=olap_rate, tpcc_weights=tpcc_weights,
                query_weights=query_weights, tpch_weights=[100 / 22] * 22 if tpch_weights == "equal" else tpch_weights,
                retry_attempts=int(retries), repetitions=int(reps), warmup=int(warmup),
                duration=int(duration), seed=int(seed))
print(json.dumps({command: dict(defaults=defaults, configurations=configurations, order_seed=int(seed))}))
PY
  if [[ "$command" == dry-run ]]; then
    printf 'Resources: %s CPUs, %s memory. Host output: %s\n' "$CPUS" "$MEMORY" "$OUTPUT_DIR"
    python3 "$repo/benchbase/benchmark/run.py" --suite "$command" --suite-file "$settings" --dry-run
    exit
  fi
fi

if [[ "$command" == resume || "$command" == analysis ]]; then
  [[ -f "$OUTPUT_DIR/campaigns/latest.json" ]] || { echo "No measurement campaign in $OUTPUT_DIR" >&2; exit 2; }
fi
mkdir -p -- "$OUTPUT_DIR"
OUTPUT_DIR=$(cd -- "$OUTPUT_DIR" && pwd -P)
export BENCHMARK_CPUS="$CPUS" BENCHMARK_MEMORY="$MEMORY"
export SOURCE_REVISION
SOURCE_REVISION=$(git -C "$repo" rev-parse HEAD)
compose=(docker compose --project-directory "$repo/benchbase" -f "$repo/benchbase/docker-compose.yml")
mount=(--user "$(id -u):$(id -g)" --volume "$OUTPUT_DIR:/benchmark-data")
# Identify the host filesystem/hardware for resume and comparison without pinning its location.
export BENCHMARK_STORAGE_ENVIRONMENT
BENCHMARK_STORAGE_ENVIRONMENT="$(hostname):$(df -P "$OUTPUT_DIR" | awk 'END {print $1}')"

plot_latest() {
  local campaign
  campaign=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["campaign_id"])' "$OUTPUT_DIR/campaigns/latest.json")
  if [[ "$command" == analysis ]]; then
    "${compose[@]}" run --rm "${mount[@]}" --entrypoint python analysis /app/run.py \
      --consolidate --campaign-root /benchmark-data/campaigns \
      --output "/benchmark-data/campaigns/$campaign/results"
  fi
  "${compose[@]}" run --rm "${mount[@]}" analysis \
    --input "/benchmark-data/campaigns/$campaign/results" --output "/benchmark-data/campaigns/$campaign/plots"
}

if [[ "$command" == analysis ]]; then
  if [[ "$BUILD_IMAGES" == 1 ]]; then "${compose[@]}" build analysis; fi
  plot_latest
  exit
fi
if [[ ( "$command" != resume && "$BUILD_IMAGES" == 1 ) || ( "$command" == resume && "$BUILD_ON_RESUME" == 1 ) ]]; then
  if [[ "$command" != check && "$GENERATE_PLOTS" == 1 ]]; then
    "${compose[@]}" build benchmark analysis
  else
    "${compose[@]}" build benchmark
  fi
fi

runner=("${compose[@]}" run --rm "${mount[@]}" -e BENCHMARK_STORAGE_ENVIRONMENT)
args=(--campaign-root /benchmark-data/campaigns)
if [[ "$command" == resume ]]; then
  args+=(--resume)
else
  chmod a+r "$settings" # Random filename; contains only public workload parameters.
  runner+=(--volume "$settings:/app/campaign-suite.json:ro")
  args+=(--suite "$command" --suite-file /app/campaign-suite.json)
  if [[ "$command" == check ]]; then args+=(--verify-only); fi
fi
latest="$OUTPUT_DIR/campaigns/latest.json"
previous=$(cat "$latest" 2>/dev/null || true)
status=0
"${runner[@]}" benchmark "${args[@]}" || status=$?
if [[ "$command" != check && "$status" != 130 && "$GENERATE_PLOTS" == 1 && -f "$latest" ]] &&
   [[ "$command" == resume || $(cat "$latest") != "$previous" ]]; then
  plot_status=0
  plot_latest || plot_status=$?
  if [[ "$status" == 0 ]]; then status=$plot_status; fi
fi
exit "$status"
