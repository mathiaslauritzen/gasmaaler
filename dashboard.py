# Gasmåler-dashboard: http://gasmaaler.local:5000
import json, sqlite3, calendar, glob, bisect
from datetime import datetime, timedelta
import cv2
from flask import Flask, Response, jsonify, request

app = Flask(__name__)


def godkendte(fra):
    db = sqlite3.connect("gas.db")
    rows = db.execute("SELECT tid, m3 FROM maalinger WHERE godkendt=1 AND tid >= ? ORDER BY tid",
                      (fra.isoformat(timespec="seconds"),)).fetchall()
    return [(datetime.fromisoformat(t), m) for t, m in rows]


HUL = timedelta(minutes=15)  # længere uden aflæsning = hul (fx slukket lys)


def stand_ved(rows, t):
    """Målerstand ved tidspunkt t. Mellem to aflæsninger regnes der en jævn linje,
    så forbrug i et hul (fx om natten uden lys) fordeles jævnt over hullet
    i stedet for at komme som én stor top, når lyset tændes igen."""
    i = bisect.bisect_right(rows, (t, float("inf")))
    if i == 0:
        return None
    if i == len(rows):
        return rows[-1][1]
    (t0, m0), (t1, m1) = rows[i - 1], rows[i]
    andel = (t - t0).total_seconds() / max((t1 - t0).total_seconds(), 1)
    return m0 + (m1 - m0) * andel


def i_hul(rows, start, slut):
    """Ligger perioden (helt eller delvist) i et hul uden aflæsninger?"""
    i = bisect.bisect_right(rows, (start, float("inf")))
    j = bisect.bisect_left(rows, (slut, float("-inf")))
    punkter = [rows[k][0] for k in range(max(i - 1, 0), min(j + 1, len(rows)))]
    return any(b - a > HUL for a, b in zip(punkter, punkter[1:]))


def forbrug_i_spand(rows, start, slut):
    if not rows or rows[0][0] > slut or start > rows[-1][0]:
        return None  # ingen målinger i/omkring perioden
    a = stand_ved(rows, start)
    b = stand_ved(rows, slut)
    if a is None:  # ingen data før start: brug første måling i spanden
        a = rows[0][1]
    return round(max(b - a, 0), 3)


def spand(rows, label, start, slut):
    return {"label": label, "m3": forbrug_i_spand(rows, start, slut),
            # Kun korte søjler markeres – et døgn har altid en nat uden lys
            "estimeret": slut - start <= timedelta(hours=6) and i_hul(rows, start, slut)}


# Periode-knapper: timer tilbage -> søjlebredde i minutter
PERIODER = {3: 5, 12: 15, 24: 30, 168: 60 * 6}


@app.route("/api/data")
def data():
    pris = json.load(open("pris.json"))
    kr, fast = pris["kr_pr_m3"], pris["fast_kr_pr_maaned"]
    nu = datetime.now()
    rows = godkendte(nu - timedelta(days=35))
    if not rows:
        return jsonify({"fejl": "Ingen data endnu"})

    seneste_t, seneste = rows[-1]
    midnat = nu.replace(hour=0, minute=0, second=0, microsecond=0)

    # Forbrug i den valgte periode og søjlebredde
    periode = int(request.args.get("periode", 24))
    bredde = PERIODER.get(periode, 30)
    antal = periode * 60 // bredde
    minutter = (nu.hour * 60 + nu.minute) // bredde * bredde
    sidste = nu.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=minutter)
    start = sidste - timedelta(minutes=bredde * (antal - 1))
    UGEDAG = ["man", "tir", "ons", "tor", "fre", "lør", "søn"]
    timer = []
    for i in range(antal):
        s = start + timedelta(minutes=bredde * i)
        label = (UGEDAG[s.weekday()] + " " if periode > 24 else "") + s.strftime("%H:%M")
        timer.append(spand(rows, label, s, s + timedelta(minutes=bredde)))

    # Forbrug pr. dag, seneste 14 dage
    dage = []
    for i in range(13, -1, -1):
        s = midnat - timedelta(days=i)
        dage.append(spand(rows, s.strftime("%d/%m"), s, s + timedelta(days=1)))

    # Døgnforbrug = gennemsnit af de seneste (op til) 7 dage
    t0, m0 = next((t, m) for t, m in rows if t >= nu - timedelta(days=7))
    timer_data = (seneste_t - t0).total_seconds() / 3600
    pr_doegn = (seneste - m0) / timer_data * 24 if timer_data > 0.5 else 0

    # Måned = faktisk målt forbrug denne måned + gennemsnit × de dage der mangler
    # (både resten af måneden og evt. dage i starten, før målingerne begyndte)
    md_start = nu.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    dage_md = calendar.monthrange(nu.year, nu.month)[1]
    md_slut = md_start + timedelta(days=dage_md)
    maalt_fra = max(md_start, rows[0][0])
    maalt_md = forbrug_i_spand(rows, maalt_fra, nu) or 0
    mangler_dage = ((maalt_fra - md_start) + (md_slut - nu)).total_seconds() / 86400
    maaned_m3 = maalt_md + pr_doegn * mangler_dage

    i_dag = forbrug_i_spand(rows, midnat, nu) or 0
    sidste_time = forbrug_i_spand(rows, nu - timedelta(hours=1), nu) or 0

    db = sqlite3.connect("gas.db")
    afvist = db.execute("SELECT COUNT(*) FROM maalinger WHERE godkendt=0 AND tid >= ?",
                        (midnat.isoformat(),)).fetchone()[0]
    godk = db.execute("SELECT COUNT(*) FROM maalinger WHERE godkendt=1 AND tid >= ?",
                      (midnat.isoformat(),)).fetchone()[0]

    # Gulvvarme: nyeste status pr. rum + antal rum der varmer pr. søjle
    rum_nu, rum_spand = [], []
    try:
        seneste_rum = db.execute("SELECT MAX(tid) FROM rum").fetchone()[0]
        if seneste_rum:
            rum_nu = [dict(zip(["rum", "luft", "gulv", "oensket", "fugt", "varmer"], r)) for r in db.execute(
                "SELECT rum, luft, gulv, oensket, fugt, varmer FROM rum WHERE tid=? ORDER BY rowid", (seneste_rum,))]
            maalinger = db.execute(
                "SELECT tid, SUM(varmer) FROM rum WHERE tid >= ? GROUP BY tid ORDER BY tid",
                (start.isoformat(timespec="seconds"),)).fetchall()
            maalinger = [(datetime.fromisoformat(t), n) for t, n in maalinger]
            for i in range(antal):
                s = start + timedelta(minutes=bredde * i)
                e = s + timedelta(minutes=bredde)
                v = [n for t, n in maalinger if s <= t < e]
                rum_spand.append({"label": timer[i]["label"], "m3": round(sum(v) / len(v), 1) if v else None})
    except sqlite3.OperationalError:
        pass  # tabellen findes ikke endnu

    return jsonify({
        "rum_nu": rum_nu, "rum_spand": rum_spand, "rum_tid": rum_nu and seneste_rum[11:16],
        "stand": seneste, "stand_tid": seneste_t.strftime("%H:%M"),
        "alder_min": round((nu - seneste_t).total_seconds() / 60),
        "i_dag_m3": i_dag, "i_dag_kr": i_dag * kr,
        "sidste_time_m3": sidste_time, "sidste_time_kr": sidste_time * kr,
        "doegn_m3": pr_doegn, "doegn_kr": pr_doegn * kr + fast * 12 / 365,
        "maaned_m3": maaned_m3, "maaned_kr": maaned_m3 * kr + fast,
        "maalt_md_m3": maalt_md, "maalt_dage": round((nu - maalt_fra).total_seconds() / 86400, 1),
        "prognose_timer": round(timer_data, 1),
        "kr_pr_m3": kr, "fast": fast,
        "timer": timer, "dage": dage, "bredde": bredde, "periode": periode,
        "godkendt_i_dag": godk, "afvist_i_dag": afvist,
    })


def gennemsnit(v):
    return sum(v) / len(v) if v else None


@app.route("/api/analyse")
def analyse():
    """Varmeanalyse: gasforbrug pr. døgn sat op mod ude- og indetemperatur.
    Bruges til at beregne husets varmetab og dimensionere en varmepumpe."""
    hus = json.load(open("hus.json"))
    kr = json.load(open("pris.json"))["kr_pr_m3"]
    kwh_m3, eta = hus["gas_kwh_pr_m3"], hus["kedel_virkningsgrad"]
    nu = datetime.now()
    rows = godkendte(nu - timedelta(days=400))
    db = sqlite3.connect("gas.db")
    try:
        vejr = db.execute("SELECT tid, temp, prognose FROM vejr ORDER BY tid").fetchall()
    except sqlite3.OperationalError:
        vejr = []
    try:
        inde = dict(db.execute(
            "SELECT substr(tid,1,10), AVG(luft) FROM rum WHERE luft IS NOT NULL GROUP BY substr(tid,1,10)").fetchall())
    except sqlite3.OperationalError:
        inde = {}

    ude_dag, ude_timer = {}, []
    for tid, temp, prog in vejr:
        ude_dag.setdefault(tid[:10], []).append(temp)
        ude_timer.append({"tid": tid, "temp": temp, "prognose": bool(prog)})

    # Hele døgn med gasmålinger før og efter
    dage = []
    if rows:
        d = rows[0][0].replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        while d + timedelta(days=1) <= rows[-1][0]:
            m3 = forbrug_i_spand(rows, d, d + timedelta(days=1))
            key = d.strftime("%Y-%m-%d")
            ude = gennemsnit(ude_dag.get(key, []))
            ind = inde.get(key) or hus["inde_temp"]
            if m3 is not None and ude is not None:
                kwh = m3 * kwh_m3 * eta
                dage.append({"dato": key, "m3": round(m3, 2), "kwh": round(kwh, 1),
                             "kw": round(kwh / 24, 2), "ude": round(ude, 1),
                             "inde": round(ind, 1), "dt": round(ind - ude, 1)})
            d += timedelta(days=1)

    # Lineær model: gennemsnitlig varmeeffekt (kW) = H × (inde - ude) + grundlast
    model = None
    if len(dage) >= 5:
        xs, ys = [g["dt"] for g in dage], [g["kw"] for g in dage]
        mx, my = gennemsnit(xs), gennemsnit(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx > 0 and max(xs) - min(xs) >= 3:
            H = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
            B = my - H * mx
            ss_tot = sum((y - my) ** 2 for y in ys)
            ss_res = sum((y - (H * x + B)) ** 2 for x, y in zip(xs, ys))
            dim_dt = hus["inde_temp"] - hus["dim_ude_temp"]
            model = {"H_w_pr_k": round(H * 1000), "grundlast_kw": round(B, 2),
                     "r2": round(1 - ss_res / ss_tot, 2) if ss_tot else None,
                     "varmebehov_dim_kw": round(H * dim_dt + B, 1),
                     "rumvarme_dim_kw": round(H * dim_dt, 1),
                     "dim_ude": hus["dim_ude_temp"], "inde": hus["inde_temp"]}

    # Prognose for de næste 7 dage ud fra vejrudsigten
    prognose = []
    for i in range(1, 8):
        key = (nu + timedelta(days=i)).strftime("%Y-%m-%d")
        ude = gennemsnit(ude_dag.get(key, []))
        if ude is None:
            continue
        p = {"dato": key, "ude": round(ude, 1)}
        if model:
            kw = max(model["H_w_pr_k"] / 1000 * (hus["inde_temp"] - ude) + model["grundlast_kw"], 0)
            p["m3"] = round(kw * 24 / (kwh_m3 * eta), 1)
            p["kr"] = round(p["m3"] * kr)
        prognose.append(p)

    return jsonify({"dage": dage, "model": model, "prognose": prognose,
                    "vejr": [v for v in ude_timer if v["tid"] >= (nu - timedelta(days=7)).isoformat()],
                    "antal_dage": len(dage), "kwh_m3": kwh_m3, "eta": eta})


@app.route("/billede")
def billede():
    fil = sorted(glob.glob("billeder/*.jpg"))[-1]
    img = cv2.imread(fil)
    cfg = json.load(open("cifre.json"))
    y0, y1 = max(cfg["y"] - 40, 0), cfg["y"] + cfg["hoejde"] + 40
    x0, x1 = max(cfg["x"][0] - 40, 0), cfg["x"][-1] + cfg["bredde"] + 120
    _, jpg = cv2.imencode(".jpg", img[y0:y1, x0:x1], [cv2.IMWRITE_JPEG_QUALITY, 80])
    return Response(jpg.tobytes(), mimetype="image/jpeg")


@app.route("/")
def forside():
    return open("dashboard.html", encoding="utf-8").read()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
