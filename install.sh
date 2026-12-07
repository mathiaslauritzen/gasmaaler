#!/bin/bash
# Installerer gasmåleren på en Raspberry Pi. Kan køres igen uden at noget går i stykker.
set -e
cd "$(dirname "$0")"
DIR="$(pwd)"
PY="$DIR/venv/bin/python3"

echo "== 1/5 Systempakker"
sudo apt update -qq
sudo apt install -y -qq python3-venv python3-opencv sqlite3 v4l-utils git wget

echo "== 2/5 Python-miljø"
[ -d venv ] || python3 -m venv --system-site-packages venv
venv/bin/pip install -q flask ai-edge-litert wavinsentio

echo "== 3/5 AI-modeller (AI-on-the-edge)"
mkdir -p model billeder
for m in dig-class11_1910_s2_q dig-class100-0182-s2_q; do
  [ -s "model/$m.tflite" ] || wget -q -O "model/$m.tflite" \
    "https://github.com/jomjol/AI-on-the-edge-device/raw/main/sd-card/config/$m.tflite"
done

echo "== 4/5 Dashboard som fast tjeneste (port 5000)"
sed "s#/home/mathias/gasmaaler#$DIR#g; s#^User=.*#User=$USER#" gasmaaler-web.service \
  | sudo tee /etc/systemd/system/gasmaaler-web.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable -q gasmaaler-web
sudo systemctl restart gasmaaler-web

echo "== 5/5 Automatisk kørsel"
crontab - << EOF
# Gasmåler – styres af install.sh (ret her og kør install.sh igen)
* * * * * cd $DIR && $PY maal.py >> log.txt 2>&1
*/5 * * * * cd $DIR && [ -f wavin.json ] && $PY wavin_hent.py >> wavin_log.txt 2>&1
7 * * * * cd $DIR && $PY vejr_hent.py >> vejr_log.txt 2>&1
23 6 * * 1 cd $DIR && $PY elpris_hent.py >> elpris_log.txt 2>&1
0 3 * * * find $DIR/billeder -name "*.jpg" -mtime +2 -delete
0 4 * * 0 cd $DIR && tail -n 20000 log.txt > log.tmp && mv log.tmp log.txt
EOF

$PY vejr_hent.py 7 || echo "(vejrdata kunne ikke hentes nu – prøver igen næste time)"
$PY elpris_hent.py || echo "(elpriser kunne ikke hentes nu – prøver igen mandag)"

echo
echo "Færdig! Dashboard: http://$(hostname).local:5000   Sigte: python3 sigte.py -> port 5001"
[ -f wavin.json ] || echo "Gulvvarme: kopiér wavin.example.json til wavin.json og skriv dit Wavin-login ind."
