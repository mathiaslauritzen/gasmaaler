# Beregner forbrug og forventet pris ud fra de godkendte aflæsninger
import json, sqlite3, calendar
from datetime import datetime, timedelta

pris = json.load(open("pris.json"))
KR = pris["kr_pr_m3"]
FAST = pris["fast_kr_pr_maaned"]

db = sqlite3.connect("gas.db")
def hent(sql, *args):
    return db.execute(sql, args).fetchone()

nu = datetime.now()
i_dag = nu.strftime("%Y-%m-%d")
for_24t = (nu - timedelta(hours=24)).isoformat(timespec="seconds")

seneste_tid, seneste = hent("SELECT tid, m3 FROM maalinger WHERE godkendt=1 ORDER BY tid DESC LIMIT 1")
start_tid, start = hent("SELECT tid, m3 FROM maalinger WHERE godkendt=1 AND tid >= ? ORDER BY tid LIMIT 1", for_24t)
dag_start = hent("SELECT m3 FROM maalinger WHERE godkendt=1 AND tid >= ? ORDER BY tid LIMIT 1", i_dag)[0]
time_start = hent("SELECT m3 FROM maalinger WHERE godkendt=1 AND tid >= ? ORDER BY tid LIMIT 1",
                  (nu - timedelta(hours=1)).isoformat(timespec="seconds"))

# Gennemsnitligt forbrug pr. time i de data vi har (højst 24 timer tilbage)
timer = (datetime.fromisoformat(seneste_tid) - datetime.fromisoformat(start_tid)).total_seconds() / 3600
pr_time = (seneste - start) / timer if timer > 0 else 0
pr_doegn = pr_time * 24
dage_i_md = calendar.monthrange(nu.year, nu.month)[1]

i_dag_m3 = seneste - dag_start
sidste_time = seneste - time_start[0] if time_start else 0

def linje(navn, m3, kr):
    print(f"{navn:<24}{m3:>9.2f} m³ {kr:>10,.0f} kr".replace(",", "."))

print(f"Målerstand {seneste:.3f} m³  (kl. {seneste_tid[11:16]})")
print(f"Pris: {KR:.2f} kr/m³" + (f" + {FAST:.2f} kr/md fast" if FAST else "") + "  (alt inkl. moms)")
print(f"Beregnet ud fra {timer:.1f} timers data\n")
linje("Sidste time", sidste_time, sidste_time * KR)
linje("I dag indtil nu", i_dag_m3, i_dag_m3 * KR)
print()
linje("Forventet pr. døgn", pr_doegn, pr_doegn * KR + FAST * 12 / 365)
linje("Forventet denne måned", pr_doegn * dage_i_md, pr_doegn * dage_i_md * KR + FAST)
if timer < 24:
    print("\nOBS: Under 24 timers data – prognosen bliver mere præcis med tiden.")
