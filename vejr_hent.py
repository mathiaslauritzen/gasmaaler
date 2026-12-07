# Henter udetemperatur for huset fra Open-Meteo (gratis, ingen konto) og gemmer i gas.db.
# Køres hver time. Gemmer både målt temperatur (fortid) og vejrudsigt (7 dage frem).
import json, sqlite3, sys, time, urllib.request
from datetime import datetime

hus = json.load(open("hus.json"))
# 7 dage tilbage hver gang: er Open-Meteo nede i nogle timer/dage, udfyldes hullet automatisk ved næste succes
dage_tilbage = int(sys.argv[1]) if len(sys.argv) > 1 else 7
url = ("https://api.open-meteo.com/v1/forecast"
       f"?latitude={hus['lat']}&longitude={hus['lon']}&hourly=temperature_2m"
       f"&past_days={dage_tilbage}&forecast_days=8&timezone=Europe%2FCopenhagen")
for forsoeg in range(4):   # Open-Meteo svarer af og til 503 (travlt) – prøv igen med pause
    try:
        data = json.load(urllib.request.urlopen(url, timeout=30))["hourly"]
        break
    except Exception as fejl:
        if forsoeg == 3:
            print(f"{datetime.now():%Y-%m-%d %H:%M}  vejr IKKE hentet: {fejl}")
            sys.exit(1)
        time.sleep(30 * (forsoeg + 1))

nu = datetime.now()
db = sqlite3.connect("gas.db")
db.execute("CREATE TABLE IF NOT EXISTS vejr (tid TEXT PRIMARY KEY, temp REAL, prognose INTEGER)")
for tid, temp in zip(data["time"], data["temperature_2m"]):
    if temp is None:
        continue
    prognose = 1 if datetime.fromisoformat(tid) > nu else 0
    db.execute("INSERT OR REPLACE INTO vejr VALUES (?,?,?)", (tid + ":00", temp, prognose))
db.commit()
print(f"{nu:%Y-%m-%d %H:%M}  vejr opdateret ({len(data['time'])} timer)")
