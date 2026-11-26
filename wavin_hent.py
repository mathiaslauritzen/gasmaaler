# Henter rumdata fra Wavin Sentio og gemmer i gas.db (køres hvert 5. minut)
# Læser KUN data – ændrer intet på gulvvarmen.
import json, sqlite3
from datetime import datetime
from wavinsentio.wavinsentio import WavinSentio

login = json.load(open("wavin.json"))
api = WavinSentio(login["email"], login["password"])
tid = datetime.now().isoformat(timespec="seconds")

db = sqlite3.connect("gas.db")
db.execute("""CREATE TABLE IF NOT EXISTS rum (
    tid TEXT, rum TEXT, luft REAL, gulv REAL, oensket REAL, fugt REAL, varmer INTEGER)""")

antal = 0
for enhed in api.get_devices():
    for r in api.get_device(enhed.name).lastConfig.sentio.rooms:
        navn = r.titlePersonalized or r.title or f"Rum {r.id}"
        varmer = 1 if r.temperatureState == "TEMPERATURE_STATE_HEATING" else 0
        db.execute("INSERT INTO rum VALUES (?,?,?,?,?,?,?)",
                   (tid, navn, r.airTemperature or None, r.floorTemperature or None,
                    r.setpointTemperature or None, r.humidity or None, varmer))
        antal += varmer
db.commit()
print(f"{tid}  {antal} rum varmer")
