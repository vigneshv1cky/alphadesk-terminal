#!/usr/bin/env bash
# Direct deploy to the GCP Always-Free e2-micro VM (alphadesk-vm, us-east1-b).
# Pulls origin/main, updates Python packages only when requirements.txt changed,
# restarts systemd service `alphadesk`, and verifies live HTTPS /healthz (~5s).
set -euo pipefail

ACCOUNT="${ALPHADESK_VM_ACCOUNT:-vignesh90085@gmail.com}"
PROJECT="${ALPHADESK_VM_PROJECT:-alphadesk-research}"
ZONE="${ALPHADESK_VM_ZONE:-us-east1-b}"
VM="${ALPHADESK_VM_NAME:-alphadesk-vm}"
HOST="${ALPHADESK_VM_HOST:-35-211-191-57.sslip.io}"

echo "Deploying origin/main to ${VM} (${ZONE})..."
gcloud compute ssh "$VM" \
  --account="$ACCOUNT" --project="$PROJECT" --zone="$ZONE" \
  --quiet --command="sudo bash -s" <<'REMOTE'
set -euo pipefail
BEFORE_REQ=$(sha256sum /opt/alphadesk/app/requirements.txt | awk '{print $1}')
sudo -u alphadesk bash -lc '
  set -euo pipefail
  cd /opt/alphadesk/app
  git fetch -q origin main
  git reset -q --hard origin/main
  git log --oneline -1
'
AFTER_REQ=$(sha256sum /opt/alphadesk/app/requirements.txt | awk '{print $1}')
if [[ "$BEFORE_REQ" != "$AFTER_REQ" ]]; then
  echo "requirements.txt changed — syncing venv..."
  sudo -u alphadesk bash -lc 'export PATH="$HOME/.local/bin:$PATH"; cd /opt/alphadesk/app && uv pip install --python .venv/bin/python -q -r requirements.txt'
fi
systemctl restart alphadesk
for i in $(seq 1 30); do
  curl -sf http://127.0.0.1:8000/healthz >/dev/null 2>&1 && break
  sleep 0.5
done
echo "local healthz: $(curl -sf http://127.0.0.1:8000/healthz)"
REMOTE

curl -sf "https://${HOST}/healthz" >/dev/null
echo "live: https://${HOST} healthy ($(git rev-parse --short origin/main))"
