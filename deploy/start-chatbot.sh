#!/usr/bin/env bash
set -euo pipefail
[[ ${EUID} -eq 0 ]] || { echo 'Run: sudo bash deploy/start-chatbot.sh [--no-build]' >&2; exit 1; }
option="${1:---build}"
[[ "$option" == --build || "$option" == --no-build ]] || { echo 'Use --build or --no-build.' >&2; exit 1; }
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
python3 deploy/check_cluster.py --role ai --env-file .env --check-bind
model="$(python3 - <<'PY'
from deploy.check_cluster import read_env
import re
values=read_env('.env')
key=values.get('CHATBOT_API_KEY','')
if len(key)<24 or key.startswith('CHANGE_ME'):
    raise SystemExit('Set a private CHATBOT_API_KEY (24+ characters) in .env; share only with VM1.')
model=values.get('CHATBOT_MODEL','qwen3:1.7b')
if not re.fullmatch(r'qwen3:(?:0\.6b|1\.7b|4b)',model):
    raise SystemExit('Use CHATBOT_MODEL=qwen3:1.7b (or 0.6b for testing on low RAM).')
print(model)
PY
)"
compose=(docker compose --env-file .env -f docker-compose.cluster.yml --profile chatbot)
if [[ "$option" == --build ]]; then "${compose[@]}" build chatbot; fi
"${compose[@]}" up -d ollama
ready=0
for attempt in {1..30}; do
    if "${compose[@]}" exec -T ollama ollama list >/dev/null 2>&1; then ready=1; break; fi
    sleep 1
done
[[ "$ready" == 1 ]] || { echo 'Ollama has not started. Check compose logs ollama.' >&2; exit 1; }
"${compose[@]}" exec -T ollama ollama pull "$model"
"${compose[@]}" up -d --no-build chatbot
# Warm the actual career prompt, model and static prefix once outside the browser deadline.
"${compose[@]}" exec -T chatbot python -m deploy.check_chatbot --warmup
"${compose[@]}" ps ollama chatbot
echo 'Chatbot warm-up passed. Run the API inference check in deploy/CHATBOT-LOCAL.md before enabling VM1.'
