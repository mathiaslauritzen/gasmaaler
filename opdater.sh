#!/bin/bash
# Henter den nyeste kode fra GitHub og genstarter dashboardet.
set -e
cd "$(dirname "$0")"
git pull
venv/bin/pip install -q flask ai-edge-litert wavinsentio
sudo systemctl restart gasmaaler-web
echo "Opdateret til: $(git log -1 --format='%h %s')"
