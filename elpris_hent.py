# Henter spotpriser for Østdanmark (DK2) fra Energi Data Service (Energinet, gratis, ingen konto)
# og gemmer gennemsnittet pr. måned i elpris.json. Bruges af varmepumpe-siden til en elpris pr. måned.
# Kilde: Energinet (www.energidataservice.dk) – Elspotprices (til 30/9-2025) og DayAheadPrices (derefter).
import json, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from datetime import datetime

API = "https://api.energidataservice.dk/dataset/"
FRA = "2023-01-01"
SKIFT = "2025-10-01"   # Elspotprices stopper 30/9-2025, DayAheadPrices fortsætter (15-min-priser)


def hent(datasaet, start, slut, kolonner):
    q = urllib.parse.urlencode({"start": start, "end": slut, "filter": json.dumps({"PriceArea": ["DK2"]}),
                                "columns": ",".join(kolonner), "limit": 0})
    for forsoeg in range(4):
        try:
            return json.load(urllib.request.urlopen(f"{API}{datasaet}?{q}", timeout=60))["records"]
        except Exception as fejl:
            if forsoeg == 3:
                print(f"{datetime.now():%Y-%m-%d %H:%M}  elpris IKKE hentet ({datasaet}): {fejl}")
                sys.exit(1)
            time.sleep(20 * (forsoeg + 1))


sum_, antal = defaultdict(float), defaultdict(int)
for r in hent("Elspotprices", FRA, SKIFT, ["HourDK", "SpotPriceDKK"]):
    if r["SpotPriceDKK"] is not None:
        m = r["HourDK"][:7]; sum_[m] += r["SpotPriceDKK"]; antal[m] += 1
for r in hent("DayAheadPrices", SKIFT, "now", ["TimeDK", "DayAheadPriceDKK"]):
    if r["DayAheadPriceDKK"] is not None:
        m = r["TimeDK"][:7]; sum_[m] += r["DayAheadPriceDKK"]; antal[m] += 1

# Gennemsnit pr. måned i kr/MWh ekskl. moms (ligevægtet over døgnet – en varmepumpe kører det meste af døgnet)
spot = {m: round(sum_[m] / antal[m], 1) for m in sorted(sum_)}
json.dump({"opdateret": f"{datetime.now():%Y-%m-%d %H:%M}", "omraade": "DK2",
           "enhed": "kr/MWh ekskl. moms, gennemsnit pr. måned",
           "kilde": "Energinet (www.energidataservice.dk)", "spot_kr_mwh": spot},
          open("elpris.json", "w"), indent=1)
print(f"{datetime.now():%Y-%m-%d %H:%M}  elpris opdateret: {len(spot)} måneder, seneste {list(spot)[-1]} = {list(spot.values())[-1]} kr/MWh")
