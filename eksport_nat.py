# Eksport af rådata for en periode som CSV (5-minutters rækker, ingen interpolation).
# Brug:  venv/bin/python eksport_nat.py 2026-12-08T18:00 2026-12-10T08:00 [2026-12-01T18:00]
#   3. argument (valgfrit) = start på en sammenligningsperiode af samme længde.
# Skriver til stdout.
import csv, sqlite3, sys
from datetime import datetime, timedelta

RUM = {"sovevaerelse": "sove", "alina": "alina", "koekken_alrum": "alrum", "spisestue": "spise"}
db = sqlite3.connect("gas.db")
alle_rum = [r for (r,) in db.execute("SELECT DISTINCT rum FROM rum")]
navn = {k: next((r for r in alle_rum if m in r.lower()), None) for k, m in RUM.items()}


def fem(t):
    t = datetime.fromisoformat(t[:19])
    return t.replace(minute=t.minute - t.minute % 5, second=0, microsecond=0)


def periode(fra, til, label):
    fra_s, til_s = fra.isoformat(), til.isoformat()
    data = {}
    for tid, rum, luft, gulv, fugt, varmer in db.execute(
            "SELECT tid, rum, luft, gulv, fugt, varmer FROM rum WHERE tid >= ? AND tid < ?", (fra_s, til_s)):
        for k, r in navn.items():
            if r == rum:
                d = data.setdefault(fem(tid), {})
                d[f"{k}_temp_C"], d[f"{k}_rf_pct"] = luft, fugt
                if k == "sovevaerelse":
                    d["sovevaerelse_gulv_temp_C"], d["sovevaerelse_aktuator_aaben"] = gulv, varmer
    for tid, temp in db.execute("SELECT tid, temp FROM vejr WHERE prognose=0 AND tid >= ? AND tid < ?",
                                (fra_s[:13], til_s[:13])):   # kun hele timer – resten er tomt
        t = datetime.fromisoformat(tid[:16])
        if fra <= t < til:
            data.setdefault(t, {})["ude_temp_C"] = temp
    for tid, m3 in db.execute("SELECT tid, m3 FROM maalinger WHERE godkendt=1 AND tid >= ? AND tid < ? ORDER BY tid",
                              (fra_s, til_s)):
        data.setdefault(fem(tid), {})["gas_maalerstand_m3"] = m3   # seneste godkendte aflæsning i 5-min-intervallet
    t, rows = fra, []
    while t < til:
        rows.append({"periode": label, "timestamp": t.isoformat(), **data.get(t, {})})
        t += timedelta(minutes=5)
    return rows


KOL = ["periode", "timestamp", "sovevaerelse_temp_C", "sovevaerelse_rf_pct", "ude_temp_C", "ude_rf_pct",
       "gulvvarme_fremloeb_C", "gulvvarme_retur_C", "sovevaerelse_gulv_temp_C", "sovevaerelse_aktuator_aaben",
       "co2_ppm", "alina_temp_C", "alina_rf_pct", "koekken_alrum_temp_C", "koekken_alrum_rf_pct",
       "spisestue_temp_C", "spisestue_rf_pct", "gas_maalerstand_m3"]
fra, til = datetime.fromisoformat(sys.argv[1]), datetime.fromisoformat(sys.argv[2])
rows = periode(fra, til, "maalt")
if len(sys.argv) > 3:
    s = datetime.fromisoformat(sys.argv[3])
    rows += periode(s, s + (til - fra), "sammenligning")
w = csv.DictWriter(sys.stdout, fieldnames=KOL, extrasaction="ignore")
w.writeheader()
for r in rows:
    w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in KOL})
print(f"# rum i Wavin: {navn}", file=sys.stderr)
