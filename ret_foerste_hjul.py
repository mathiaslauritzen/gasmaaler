# Engangs-oprydning: aflæsninger hvor første hjul blev læst som 9 (eller 3) i stedet for 0.
# Retter m³-værdien og godkender de rækker, der KUN blev afvist pga. den fejl.
# Uskarpe billeder røres ikke.
import bisect, sqlite3
from datetime import datetime

db = sqlite3.connect("gas.db")
mistaenkt = db.execute(
    "SELECT rowid, tid, m3 FROM maalinger WHERE grund NOT IN ('uskarpt','usikker placering') AND ("
    "(godkendt = 1 AND m3 >= 10000) OR grund LIKE '%(+9000%' OR grund LIKE '%(-8999%' OR grund LIKE '%(-9000%' "
    "OR grund LIKE '%(+3000%' OR grund LIKE '%(+2999%')").fetchall()

# Pålidelige aflæsninger at sammenligne med: godkendte under 10.000 m³
gode = db.execute("SELECT tid, m3 FROM maalinger WHERE godkendt = 1 AND m3 < 10000 ORDER BY tid").fetchall()
tider = [datetime.fromisoformat(t) for t, _ in gode]

godk = afvist = 0
for rowid, tid, m3 in mistaenkt:
    rettet = round(m3 % 10000, 3)
    t = datetime.fromisoformat(tid)
    i = bisect.bisect_left(tider, t)
    naboer = [gode[j][1] for j in (i - 1, i) if 0 <= j < len(gode)]
    # Godkend kun, hvis den rettede værdi ligger mellem (eller tæt på) naboerne
    ok = naboer and min(naboer) - 0.05 <= rettet <= max(naboer) + 0.5
    db.execute("UPDATE maalinger SET m3 = ?, godkendt = ?, grund = ? WHERE rowid = ?",
               (rettet, 1 if ok else 0, "rettet: første hjul" if ok else "første hjul forkert", rowid))
    godk += bool(ok); afvist += not ok
db.commit()
print(f"{len(mistaenkt)} aflæsninger med forkert første hjul: {godk} rettet og godkendt, {afvist} afvist")
print("godkendte værdier ligger nu mellem", db.execute("SELECT MIN(m3), MAX(m3) FROM maalinger WHERE godkendt=1").fetchone())
