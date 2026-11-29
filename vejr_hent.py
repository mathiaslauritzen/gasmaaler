# Henter udetemperatur for huset fra Open-Meteo (gratis, ingen konto) og gemmer i gas.db.
# Køres hver time. Gemmer både målt temperatur (fortid) og vejrudsigt (7 dage frem).
import json, sqlite3, sys, urllib.request
from datetime import datetime

hus = json.load(open("hus.json"))
dage_tilbage = int(sys.argv[1]) if len(sys.argv) > 1 else 2
url = ("https://api.open-meteo.com/v1/forecast"
       f"?latitude={hus['lat']}&longitude={hus['lon']}&hourly=temperature_2m"
       f"&past_days={dage_tilbage}&forecast_days=8&timezone=Europe%2FCopenhagen")
data = json.load(urllib.request.urlopen(url, timeout=30))["hourly"]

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
