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


HUL = timedelta(minutes=15)
GRAD_BASIS = 17   # °C – graddage regnes som 17 − døgnets udetemperatur (dansk standard)  # længere uden aflæsning = hul (fx slukket lys)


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


def advarsel():
    """Tekst til en advarsel øverst på dashboardet, hvis kameraet er væk eller intet er godkendt i lang tid."""
    db = sqlite3.connect("gas.db")
    sidst = db.execute("SELECT tid, grund FROM maalinger ORDER BY tid DESC LIMIT 1").fetchone()
    godk = db.execute("SELECT tid FROM maalinger WHERE godkendt=1 ORDER BY tid DESC LIMIT 1").fetchone()
    if sidst and sidst[1] == "kamera mangler":
        return (f"Kameraet er ikke fundet (siden ca. {godk[0][11:16] if godk else '?'}). "
                "Tag webcam'ets USB-stik ud og sæt det i igen – eller genstart Pi'en.")
    if godk and datetime.now() - datetime.fromisoformat(godk[0]) > timedelta(hours=12):
        return (f"Ingen godkendte aflæsninger siden {godk[0][8:10]}/{int(godk[0][5:7])} kl. {godk[0][11:16]}. "
                "Tjek lyset og kameraet (live-sigte: venv/bin/python sigte.py).")
    return None


def nedbrud(fra):
    """Perioder hvor Pi'en var slukket/nede: ingen rækker overhovedet i databasen
    (heller ikke afviste). Mørke nætter giver stadig afviste rækker, så de tæller ikke."""
    db = sqlite3.connect("gas.db")
    tider = [datetime.fromisoformat(t) for (t,) in db.execute(
        "SELECT tid FROM maalinger WHERE tid >= ? ORDER BY tid", (fra.isoformat(timespec="seconds"),))]
    return [(a, b) for a, b in zip(tider, tider[1:]) if b - a > HUL]


def nede_min(nede, start, slut):
    """Minutter af perioden hvor Pi'en var nede."""
    s = sum(max((min(b, slut) - max(a, start)).total_seconds(), 0) for a, b in nede)
    return round(s / 60)


def spand(rows, label, start, slut, nede=()):
    nm = nede_min(nede, start, slut)
    return {"label": label, "m3": forbrug_i_spand(rows, start, slut), "nede_min": nm,
            # Korte søjler i et hul markeres; hele døgn kun hvis Pi'en var nede over en time
            # (et døgn har altid en nat uden lys)
            "estimeret": (slut - start <= timedelta(hours=6) and i_hul(rows, start, slut)) or nm >= 60}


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
    nede = nedbrud(nu - timedelta(days=35))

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
        timer.append(spand(rows, label, s, s + timedelta(minutes=bredde), nede))

    # Forbrug pr. dag, seneste 14 dage
    dage = []
    for i in range(13, -1, -1):
        s = midnat - timedelta(days=i)
        dage.append(spand(rows, s.strftime("%d/%m"), s, s + timedelta(days=1), nede))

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
        "godkendt_i_dag": godk, "afvist_i_dag": afvist, "advarsel": advarsel(),
        "nedbrud": [{"fra": a.strftime("%d/%m %H:%M"), "til": b.strftime("%d/%m %H:%M"),
                     "timer": round((b - a).total_seconds() / 3600, 1),
                     "m3": forbrug_i_spand(rows, a, b)}
                    for a, b in nede if b - a >= timedelta(hours=1)][-3:],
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
    nede = nedbrud(nu - timedelta(days=400))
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
                nm = nede_min(nede, d, d + timedelta(days=1))
                # Forsøg (fx lav fremløbstemperatur) markeres i hus.json med "udelad_til"
                test = next((h for h in hus.get("haendelser", [])
                             if h.get("udelad_til") and h["dato"] <= key <= h["udelad_til"]), None)
                dage.append({"dato": key, "m3": round(m3, 2), "kwh": round(kwh, 1),
                             "kw": round(kwh / 24, 2), "ude": round(ude, 1),
                             "inde": round(ind, 1), "dt": round(ind - ude, 1),
                             "gd": round(max(GRAD_BASIS - ude, 0), 1),
                             # Var Pi'en nede over 1 time, var fyret måske også slukket
                             # (fx under arbejde på varmeanlægget) – døgnet er ikke typisk
                             "udeladt": nm >= 60 or test is not None, "nede_min": nm,
                             "grund": "forsøg: " + test["tekst"][:60] if test else ("Pi nede" if nm >= 60 else "")})
            d += timedelta(days=1)

    # Graddage-model (samme metode som Evida og varmeværkerne):
    #   gas pr. døgn = grundforbrug + k × graddage,   graddage = 17 °C − døgnets udetemperatur (min. 0)
    # Under 17 °C ude skal huset varmes; de sidste grader op til ~21 °C dækkes af sol, mennesker og apparater.
    # Grundforbruget (varmt vand + fyrets tomgang) kan ikke måles om vinteren, så det antages (hus.json),
    # og k findes enten fra Evida-kalibreringen (mange døgn) eller fra Pi'ens egne døgn.
    model = None
    brug = [g for g in dage if not g["udeladt"]]
    grund_m3 = hus.get("sommer_m3_pr_doegn", 1.0)
    k_dag = r2 = None
    if len(brug) >= 3 and sum(g["gd"] ** 2 for g in brug) > 0:
        k_dag = sum(g["gd"] * (g["m3"] - grund_m3) for g in brug) / sum(g["gd"] ** 2 for g in brug)
        ys = [g["m3"] for g in brug]; my = gennemsnit(ys)
        ss_tot = sum((y - my) ** 2 for y in ys)
        ss_res = sum((g["m3"] - grund_m3 - k_dag * g["gd"]) ** 2 for g in brug)
        r2 = round(1 - ss_res / ss_tot, 2) if ss_tot else None
    kal = kalibrering(hus, db)
    if kal and not kal.get("fejl"):
        k, kilde = kal["m3_pr_graddag"], f"Evida-kalibrering {kal['fra'][8:]}/{int(kal['fra'][5:7])}–{kal['til'][8:]}/{int(kal['til'][5:7])} ({kal['dage']:.0f} døgn, {kal['graddage']} graddage)"
    elif k_dag and len(brug) >= 5:
        k, kilde = k_dag, f"Pi'ens {len(brug)} hele døgn"
    else:
        k = None
    if k:
        H = k * kwh_m3 * eta / 24                      # kW varme pr. grad (= pr. graddag pr. døgn / 24)
        grund_kw = grund_m3 * kwh_m3 * eta / 24
        dim_gd = GRAD_BASIS - hus["dim_ude_temp"]
        model = {"k_m3_pr_graddag": round(k, 3), "k_dag": k_dag and round(k_dag, 3), "kilde": kilde,
                 "H_w_pr_k": round(H * 1000), "grundlast_kw": round(grund_kw, 2), "grund_m3": grund_m3,
                 "grund_antaget": "sommer_m3_pr_doegn" not in hus, "r2": r2,
                 "varmebehov_dim_kw": round(H * dim_gd + grund_kw, 1),
                 "rumvarme_dim_kw": round(H * dim_gd, 1),
                 "dim_ude": hus["dim_ude_temp"], "basis": GRAD_BASIS, "inde": hus["inde_temp"]}

    # Prognose for de næste 7 dage ud fra vejrudsigten
    prognose = []
    for i in range(1, 8):
        key = (nu + timedelta(days=i)).strftime("%Y-%m-%d")
        ude = gennemsnit(ude_dag.get(key, []))
        if ude is None:
            continue
        p = {"dato": key, "ude": round(ude, 1)}
        if model:
            p["m3"] = round(model["grund_m3"] + model["k_m3_pr_graddag"] * max(GRAD_BASIS - ude, 0), 1)
            p["kr"] = round(p["m3"] * kr)
        prognose.append(p)

    return jsonify({"dage": dage, "model": model, "prognose": prognose,
                    "vejr": [v for v in ude_timer if v["tid"] >= (nu - timedelta(days=7)).isoformat()],
                    "antal_dage": len(brug), "haendelser": hus.get("haendelser", []), "kwh_m3": kwh_m3, "eta": eta})


@app.route("/api/rum_dage")
def rum_dage():
    """Gulvvarme pr. rum pr. døgn: hvor stor en del af tiden varmer rummet, temperatur og fugt.
    Sammenlignes før/efter seneste ændring i huset (fx ny radiator)."""
    hus = json.load(open("hus.json"))
    db = sqlite3.connect("gas.db")
    try:
        rumliste = [r for (r,) in db.execute("SELECT DISTINCT rum FROM rum ORDER BY rum")]
    except sqlite3.OperationalError:
        return jsonify({"rumliste": [], "dage": []})
    rum = request.args.get("rum") or next((r for r in rumliste if "alrum" in r.lower()), rumliste[0] if rumliste else None)
    rows = db.execute("""SELECT substr(tid,1,10), AVG(varmer)*100, AVG(luft), AVG(oensket), AVG(fugt), AVG(gulv), COUNT(*)
                         FROM rum WHERE rum=? GROUP BY substr(tid,1,10) ORDER BY 1""", (rum,)).fetchall()
    try:
        ude = dict(db.execute("SELECT substr(tid,1,10), AVG(temp) FROM vejr WHERE prognose=0 GROUP BY substr(tid,1,10)").fetchall())
    except sqlite3.OperationalError:
        ude = {}
    i_dag = datetime.now().strftime("%Y-%m-%d")
    dage = []
    for dato, pct, luft, oensket, fugt, gulv, n in rows:
        u = ude.get(dato)
        d = {"dato": dato, "varmer_pct": round(pct, 1), "luft": luft and round(luft, 1),
             "oensket": oensket and round(oensket, 1), "fugt": fugt and round(fugt), "gulv": gulv and round(gulv, 1),
             "ude": u and round(u, 1), "delvis": dato == i_dag or n < 200}
        # Varmetid pr. grads forskel – så døgn med forskelligt vejr kan sammenlignes
        if u is not None and oensket and oensket - u > 3:
            d["pct_pr_grad"] = round(pct / (oensket - u), 2)
        dage.append(d)

    haendelser = hus.get("haendelser", [])
    skille = haendelser[-1]["dato"] if haendelser else None
    def snit(liste, felt):
        v = [d[felt] for d in liste if d.get(felt) is not None and not d["delvis"]]
        return round(sum(v) / len(v), 2) if v else None
    sammen = None
    if skille:
        foer = [d for d in dage if d["dato"] < skille]
        efter = [d for d in dage if d["dato"] > skille]  # selve dagen er blandet
        sammen = {"skille": skille, "tekst": haendelser[-1]["tekst"]}
        for navn, liste in (("foer", foer), ("efter", efter)):
            sammen[navn] = {"dage": len([d for d in liste if not d["delvis"]]),
                            **{f: snit(liste, f) for f in ("varmer_pct", "pct_pr_grad", "luft", "oensket", "fugt", "ude")}}
    return jsonify({"rum": rum, "rumliste": rumliste, "dage": dage, "sammenligning": sammen})


@app.route("/api/varmepumpe")
def varmepumpe_data():
    """Timevis varmebehov i den målte periode + udetemperatur.
    Selve varmepumpe-beregningen sker i browseren, så man kan skrue på antagelserne."""
    hus = json.load(open("hus.json"))
    pris = json.load(open("pris.json"))
    kwh_m3, eta = hus["gas_kwh_pr_m3"], hus["kedel_virkningsgrad"]
    nu = datetime.now()
    rows = godkendte(nu - timedelta(days=60))
    db = sqlite3.connect("gas.db")
    try:
        ude = {t[:13]: temp for t, temp in db.execute("SELECT tid, temp FROM vejr WHERE prognose=0")}
    except sqlite3.OperationalError:
        ude = {}
    timer = []
    if rows:
        t = rows[0][0].replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        senest = None
        while t + timedelta(hours=1) <= rows[-1][0]:
            m3 = forbrug_i_spand(rows, t, t + timedelta(hours=1)) or 0
            senest = ude.get(t.strftime("%Y-%m-%dT%H"), senest)
            if senest is not None:
                timer.append([t.strftime("%Y-%m-%dT%H"), round(m3, 4), round(senest, 1)])
            t += timedelta(hours=1)
    # Varmetabsmodellen genbruges til et skøn over et helt normalår
    model = analyse().get_json()["model"]
    kal = kalibrering(hus, db)
    return jsonify({"timer": timer, "kwh_m3": kwh_m3, "eta": eta,
                    "kr_pr_m3": pris["kr_pr_m3"], "fast_kr_pr_maaned": pris["fast_kr_pr_maaned"],
                    "varmtvand_kwh_pr_doegn": hus.get("varmtvand_kwh_pr_doegn", 5),
                    "inde_temp": hus["inde_temp"], "dim_ude": hus["dim_ude_temp"],
                    "model": model, "haendelser": hus.get("haendelser", []),
                    "aarsforbrug_m3": hus.get("aarsforbrug_m3"),
                    "sommer_m3_pr_doegn": hus.get("sommer_m3_pr_doegn"), "kalibrering": kal,
                    "el": pris.get("el"), "elpris": laes_elpris()})


def laes_elpris():
    try:
        return json.load(open("elpris.json"))
    except (OSError, ValueError):
        return None


def kalibrering(hus, db):
    """Graddage-kalibrering ud fra en kendt målerstand (fx Evidas aflæsning) og den seneste aflæsning.
    Forbrug = grundforbrug × dage + m³ pr. graddag × graddage  →  m³ pr. graddag.
    Grundforbruget (varmt vand + fyrets tomgang) kan ikke adskilles uden sommerdata, så det antages."""
    k = hus.get("kalibrering")
    if not k:
        return None
    fra = datetime.fromisoformat(k["dato"])
    sidst = db.execute("SELECT tid, m3 FROM maalinger WHERE godkendt=1 ORDER BY tid DESC LIMIT 1").fetchone()
    if not sidst:
        return None
    til, m3_til = datetime.fromisoformat(sidst[0]), sidst[1]
    try:
        dag_temp = dict(db.execute("""SELECT substr(tid,1,10), AVG(temp) FROM vejr WHERE prognose=0
                                      AND tid >= ? AND tid < ? GROUP BY substr(tid,1,10) HAVING COUNT(*) >= 20""",
                                   (fra.strftime("%Y-%m-%d"), til.strftime("%Y-%m-%d"))).fetchall())
    except sqlite3.OperationalError:
        dag_temp = {}
    dage = (til - fra).total_seconds() / 86400
    hele = int(dage)
    if not dag_temp or len(dag_temp) < 0.9 * hele:
        return {"fejl": f"Mangler vejrdata: {len(dag_temp)} af {hele} døgn. Kør: venv/bin/python vejr_hent.py 92"}
    gd_kendt = sum(max(17 - t, 0) for t in dag_temp.values())
    graddage = gd_kendt * dage / len(dag_temp)   # manglende døgn får gennemsnittet
    m3 = m3_til - k["m3"]
    grund = hus.get("sommer_m3_pr_doegn", 1.0)
    pr_gd = (m3 - grund * dage) / graddage if graddage > 0 else None
    if not pr_gd or pr_gd <= 0:
        return {"fejl": "Kalibreringen giver ikke mening (tjek målerstand og dato)"}
    return {"fra": k["dato"], "til": til.strftime("%Y-%m-%d"), "dage": round(dage, 1), "m3": round(m3, 1),
            "graddage": round(graddage), "grund_m3_dag": grund, "grund_antaget": "sommer_m3_pr_doegn" not in hus,
            "m3_pr_graddag": round(pr_gd, 3), "aar_m3": round(pr_gd * 2906 + grund * 365)}


@app.route("/forklaring")
def forklaring_side():
    return open("forklaring.html", encoding="utf-8").read()


@app.route("/varmepumpe")
def varmepumpe_side():
    return open("varmepumpe.html", encoding="utf-8").read()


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
