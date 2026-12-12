import os
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")  # skjul harmløse GStreamer-advarsler
import cv2, json, sys, math, sqlite3, statistics, time, fcntl
import numpy as np
from datetime import datetime
from ai_edge_litert.interpreter import Interpreter

MODEL_HEL = "model/dig-class11_1910_s2_q.tflite"
MODEL_FIN = "model/dig-class100-0182-s2_q.tflite"
DB = "gas.db"
QMAX = 10          # målerens maks. flow i m³/time (står på måleren)
MIN_SKARPHED = 100 # under dette er billedet uskarpt (kameraet fokuserer)
MIN_MATCH = 0.5    # under dette kan programmet ikke finde tal-hjulene sikkert


def skarphed(billede, cfg=None):
    cfg = cfg or json.load(open("cifre.json"))
    x0, x1 = cfg["x"][0], cfg["x"][-1] + cfg["bredde"]
    omraade = billede[cfg["y"]:cfg["y"] + cfg["hoejde"], x0:x1]
    return cv2.Laplacian(cv2.cvtColor(omraade, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()


LAAS = "/tmp/gasmaaler-kamera.lock"


def laas_kamera(vent=0):
    """Kun ét program ad gangen må bruge kameraet. Returnerer en lås (eller None hvis optaget)."""
    f = open(LAAS, "w")
    for _ in range(int(vent * 2) + 1):
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            time.sleep(0.5)
    f.close()
    return None


def find_kamera():
    """Webcam'et hedder normalt /dev/video0, men efter et USB-udfald kan det komme tilbage som video1, video2 …"""
    import glob
    for dev in sorted(glob.glob("/dev/video*"), key=lambda d: int(d[10:]) if d[10:].isdigit() else 99):
        k = cv2.VideoCapture(dev, cv2.CAP_V4L2)
        if k.isOpened() and k.read()[0]:
            return k
        k.release()
    return None


def kamera_mangler():
    """Gem én række, så dashboardet kan vise at kameraet er væk (højst én pr. 10 min)."""
    db = sqlite3.connect(DB)
    seneste = db.execute("SELECT tid FROM maalinger WHERE grund='kamera mangler' ORDER BY tid DESC LIMIT 1").fetchone()
    if not seneste or (datetime.now() - datetime.fromisoformat(seneste[0])).total_seconds() > 600:
        db.execute("INSERT INTO maalinger (tid, m3, hjul, godkendt, grund, billede) VALUES (?, NULL, '', 0, 'kamera mangler', '')",
                   (datetime.now().isoformat(timespec="seconds"),))
        db.commit()
    sys.exit("Kamera ikke fundet – sidder USB-stikket i? (tjek: ls /dev/video*)")


def tag_billede():
    laas = laas_kamera(vent=10)
    if laas is None:
        sys.exit("Kameraet er optaget (sigte.py kører) – springer over")
    kamera = find_kamera()
    if kamera is None:
        laas.close()
        kamera_mangler()
    kamera.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
    kamera.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
    for _ in range(15):
        kamera.read()
    # Prøv op til 5 gange at få et skarpt billede
    for _ in range(5):
        ok, billede = kamera.read()
        if ok and skarphed(billede) >= MIN_SKARPHED:
            break
        time.sleep(0.5)
    kamera.release()
    laas.close()
    if not ok:
        sys.exit("Kunne ikke tage billede")
    fil = f"billeder/{datetime.now():%Y%m%d_%H%M%S}.jpg"
    cv2.imwrite(fil, billede)
    return fil, billede


def lav_model(fil):
    m = Interpreter(fil)
    m.allocate_tensors()
    return m


def kør(model, ciffer):
    model.set_tensor(model.get_input_details()[0]["index"], ciffer[None])
    model.invoke()
    return model.get_tensor(model.get_output_details()[0]["index"])[0]


HEL = lav_model(MODEL_HEL)    # svarer 0-9, eller 10 = "midt imellem"
FIN = lav_model(MODEL_FIN)    # svarer 0.0-9.9


def find_hjul(billede):
    """Finder tal-hjulene i billedet, selvom kameraet har flyttet sig.
    Leder efter referencebilledet (også lidt større/mindre) og flytter firkanterne med."""
    cfg = json.load(open("cifre.json"))
    ref = cv2.imread("reference.png", cv2.IMREAD_GRAYSCALE) if "reference" in cfg else None
    if ref is None:
        cfg["match"] = None
        return cfg
    graa = cv2.cvtColor(billede, cv2.COLOR_BGR2GRAY)
    bedst = (-1, 1.0, (0, 0))
    for skala in (0.9, 0.95, 1.0, 1.05, 1.1):
        r = cv2.resize(ref, None, fx=skala, fy=skala)
        if r.shape[0] >= graa.shape[0] or r.shape[1] >= graa.shape[1]:
            continue
        res = cv2.matchTemplate(graa, r, cv2.TM_CCOEFF_NORMED)
        _, score, _, pos = cv2.minMaxLoc(res)
        if score > bedst[0]:
            bedst = (score, skala, pos)
    score, skala, (px, py) = bedst
    rx, ry = cfg["reference"]["x"], cfg["reference"]["y"]
    # Omregn firkanterne til den nye placering og størrelse
    cfg["x"] = [round(px + (x - rx) * skala) for x in cfg["x"]]
    cfg["y"] = round(py + (cfg["y"] - ry) * skala)
    cfg["bredde"] = round(cfg["bredde"] * skala)
    cfg["hoejde"] = round(cfg["hoejde"] * skala)
    cfg["match"] = {"score": round(score, 2), "skala": skala,
                    "flyttet": [px - rx, py - ry]}
    return cfg


def aflaes(billede, cfg=None):
    cfg = cfg or find_hjul(billede)
    hel_svar, fin_svar = [], []
    for x in cfg["x"]:
        y, b, h = cfg["y"], cfg["bredde"], cfg["hoejde"]
        c = cv2.resize(billede[y:y+h, x:x+b], (20, 32), interpolation=cv2.INTER_AREA)
        c = cv2.cvtColor(c, cv2.COLOR_BGR2RGB).astype(np.float32)
        hel_svar.append(int(kør(HEL, c).argmax()))
        fin_svar.append(kør(FIN, c).argmax() / 10)

    # Sidste hjul: brug den fine model (giver også liter-brøkdelen)
    cifre = [0] * len(hel_svar)
    hoejre = fin_svar[-1]
    for i in range(len(hel_svar) - 2, -1, -1):
        if hel_svar[i] <= 9:
            # Hjulet står tydeligt på et tal
            cifre[i] = hel_svar[i]
            hoejre = hel_svar[i]
        else:
            # Hjulet står midt imellem: afgør det ud fra hjulet til højre
            v = fin_svar[i]
            cifre[i] = (math.floor(v + 0.2) if hoejre >= 7 else round(v)) % 10
            hoejre = v

    tekst = "".join(str(c) for c in cifre[:-1])
    m3 = int(tekst[:5]) + int(tekst[5:]) / 100 + fin_svar[-1] / 1000
    hjul = " ".join([str(h) if h <= 9 else "~" for h in hel_svar[:-1]] + [f"{fin_svar[-1]:.1f}"])
    return round(m3, 3), hjul


def gem(tid, m3, hjul, fil, skarp, match=1.0):
    db = sqlite3.connect(DB)
    db.execute("""CREATE TABLE IF NOT EXISTS maalinger (
        tid TEXT, m3 REAL, hjul TEXT, godkendt INTEGER, grund TEXT, billede TEXT)""")

    # Sammenlign med MEDIANEN af de seneste 5 aflæsninger (godkendte eller ej).
    # Så kan én forkert aflæsning ikke blokere alle de næste.
    seneste = db.execute(
        "SELECT tid, m3 FROM maalinger WHERE grund NOT IN ('uskarpt', 'usikker placering', 'kamera mangler') AND m3 IS NOT NULL "
        "ORDER BY tid DESC LIMIT 5").fetchall()
    godkendt, grund = 1, ""
    # Første hjul (titusinder) kan ikke ændre sig på et minut – og læses af og til som 9 i stedet for 0.
    # Brug titusinderne fra seneste godkendte aflæsning, så 93257 m³ bliver til 3257 m³.
    sidste = db.execute("SELECT m3 FROM maalinger WHERE godkendt=1 ORDER BY tid DESC LIMIT 1").fetchone()
    if sidste and abs(m3 - sidste[0]) > 5000:
        rettet = round(m3 % 10000 + sidste[0] // 10000 * 10000, 3)
        if abs(rettet - sidste[0]) < 100:
            m3, hjul = rettet, "0" + hjul[1:] if hjul else hjul
    if skarp < MIN_SKARPHED:
        godkendt, grund = 0, "uskarpt"
    elif match < MIN_MATCH:
        godkendt, grund = 0, "usikker placering"
    elif len(seneste) >= 3:
        ref = statistics.median(m for _, m in seneste)
        ref_tid = datetime.fromisoformat(sorted(seneste, key=lambda r: r[1])[len(seneste) // 2][0])
        timer = max((tid - ref_tid).total_seconds() / 3600, 0)
        forskel = m3 - ref
        if forskel < -0.005:
            godkendt, grund = 0, f"gik baglæns ({forskel:+.3f})"
        elif forskel > QMAX * timer + 0.02:
            godkendt, grund = 0, f"for stort spring ({forskel:+.3f})"

    db.execute("INSERT INTO maalinger VALUES (?,?,?,?,?,?)",
               (tid.isoformat(timespec="seconds"), m3, hjul, godkendt, grund, fil))
    db.commit()
    return godkendt, grund


def behandl(tid, fil, billede):
    cfg = find_hjul(billede)
    skarp = skarphed(billede, cfg)
    m3, hjul = aflaes(billede, cfg)
    match = cfg["match"]["score"] if cfg["match"] else 1.0
    if hjul.startswith("~"):
        match = 0  # første hjul skifter næsten aldrig – kan det ikke læses, sidder firkanterne forkert
    godkendt, grund = gem(tid, m3, hjul, fil, skarp, match)
    status = "OK" if godkendt else f"AFVIST: {grund}"
    flyt = ""
    if cfg["match"]:
        dx, dy = cfg["match"]["flyttet"]
        if abs(dx) > 3 or abs(dy) > 3 or cfg["match"]["skala"] != 1.0:
            flyt = f"  (kamera flyttet {dx:+d},{dy:+d} px, skala {cfg['match']['skala']})"
        if cfg["match"]["score"] < 0.5:
            flyt += f"  ADVARSEL: usikker placering (match {cfg['match']['score']})"
    print(f"{tid:%Y-%m-%d %H:%M:%S}  {m3:.3f} m³  [{hjul}]  {status}{flyt}")


if __name__ == "__main__":
    fil, billede = tag_billede()
    behandl(datetime.now(), fil, billede)
