#!/usr/bin/env bash
set -euo pipefail
[[ ${EUID} -eq 0 ]] || { echo 'Run: sudo bash deploy/start-cluster.sh ROLE [--no-build]' >&2; exit 1; }
role="${1:?Choose web, crawler, database, ai or monitoring}"
build_option="${2:---build}"
[[ "$build_option" == --build || "$build_option" == --no-build ]] || { echo 'Only --build or --no-build is supported.' >&2; exit 1; }
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$project_dir"
python3 deploy/check_cluster.py --role "$role" --env-file .env --check-bind --network
install -d -m 0755 runtime runtime/monitor-private
install -d -o 1000 -g 1000 -m 0755 reports runtime/monitoring runtime/scheduler
compose=(docker compose --env-file .env -f docker-compose.cluster.yml --profile "$role")
if [[ "$role" == crawler ]]; then
    if [[ "$build_option" == --build ]]; then "${compose[@]}" build crawler scheduler; fi
    # Initialize schema/sources before either worker or scheduler can query an empty DB.
    "${compose[@]}" run --rm --no-deps crawler python -m backend.seed
    "${compose[@]}" up -d --no-build
else
    "${compose[@]}" up -d "$build_option"
fi
if [[ "$role" == web ]]; then "${compose[@]}" exec -T web nginx -s reload; fi
"${compose[@]}" ps
