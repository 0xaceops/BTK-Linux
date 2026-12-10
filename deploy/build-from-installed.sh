#!/usr/bin/env bash
# Build on the installed runtime. Does not restart services or remove images.
set -euo pipefail
[[ ${EUID} -eq 0 ]] || { echo 'Run: sudo bash deploy/build-from-installed.sh web|crawler' >&2; exit 1; }
role="${1:?Choose web or crawler}"
case "$role" in
    web) services=(gateway) ;;
    crawler) services=(crawler scheduler) ;;
    *) echo 'Only web and crawler use this runtime. AI must use Dockerfile.ai.' >&2; exit 1 ;;
esac
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$project_dir"
compose=(docker compose --env-file .env -f docker-compose.cluster.yml --profile "$role")
targets=()
base_id=''
for service in "${services[@]}"; do
    mapfile -t containers < <("${compose[@]}" ps -aq "$service")
    [[ ${#containers[@]} -eq 1 && -n "${containers[0]}" ]] || { echo "Expected one existing $service container; use the normal build if this is a fresh VM." >&2; exit 1; }
    [[ -n "$base_id" ]] || base_id="$(docker inspect --format '{{.Image}}' "${containers[0]}")"
    image_ref="$(docker inspect --format '{{.Config.Image}}' "${containers[0]}")"
    [[ "$image_ref" != sha256:* ]] || { echo 'Compose image must have a named tag.' >&2; exit 1; }
    targets+=("$image_ref")
done
stamp="$(date -u +%Y%m%dT%H%M%S%NZ)"
backup="careerhub-base:${services[0]}-$stamp"
candidate="careerhub-update:${services[0]}-$stamp"
docker tag "$base_id" "$backup"
docker build --pull=false --progress=plain --build-arg "BASE_IMAGE=$backup" \
    -f deploy/Dockerfile.incremental -t "$candidate" .
for target in "${targets[@]}"; do docker tag "$candidate" "$target"; done
echo "Updated image tags: ${targets[*]}"
echo "Previous base image retained: $backup"
echo "Apply with: sudo bash deploy/start-cluster.sh $role --no-build"
