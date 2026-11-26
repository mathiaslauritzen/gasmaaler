# Live-sigte til at stille kameraet: http://gasmaaler.local:5001
# Viser kameraets billede med de grønne firkanter, som programmet selv finder.
# Den automatiske aflæsning springer selv over, mens sigtet kører. Stop med control + C.
import sys
import cv2
from flask import Flask, Response
import maal

# Lås kameraet, så den automatiske aflæsning holder pause, mens sigtet kører
laas = maal.laas_kamera(vent=15)
if laas is None:
    sys.exit("Kameraet er optaget – prøv igen om et øjeblik")

app = Flask(__name__)
kamera = cv2.VideoCapture(0)
kamera.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
kamera.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)


@app.route("/")
def forside():
    return """<!DOCTYPE html><html><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1"><title>Sigte</title></head>
    <body style="margin:0;background:#111;color:#eee;font-family:system-ui;padding:12px">
    <h3 style="margin:0 0 8px">Gasmåler – sigte</h3>
    <div style="font-size:14px;margin-bottom:8px">Grøn tekst = programmet kan finde hjulene. Rød = flyt kameraet.</div>
    <img src="/billede" id="b" style="width:100%">
    <script>setInterval(()=>{document.getElementById("b").src="/billede?"+Date.now()},1000)</script>
    </body></html>"""


@app.route("/billede")
def billede():
    for _ in range(2):
        kamera.read()
    ok, frame = kamera.read()
    if not ok:
        return Response(status=503)
    cfg = maal.find_hjul(frame)
    m3, hjul = maal.aflaes(frame, cfg)
    skarp = maal.skarphed(frame, cfg)
    score = cfg["match"]["score"] if cfg["match"] else 0
    god = score >= 0.6 and skarp >= maal.MIN_SKARPHED
    farve = (0, 220, 0) if god else (0, 0, 255)
    for x in cfg["x"]:
        cv2.rectangle(frame, (x, cfg["y"]), (x + cfg["bredde"], cfg["y"] + cfg["hoejde"]), farve, 3)
    tekst = [f"Match {score:.2f} (skal over 0.60)   Skarphed {skarp:.0f} (skal over {maal.MIN_SKARPHED})",
             f"Aflaest: {m3:.3f} m3   [{hjul}]"]
    if cfg["match"]:
        dx, dy = cfg["match"]["flyttet"]
        tekst.append(f"Flyttet {dx:+d},{dy:+d} px  skala {cfg['match']['skala']}")
    for i, t in enumerate(tekst):
        cv2.putText(frame, t, (20, 50 + i * 45), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 6)
        cv2.putText(frame, t, (20, 50 + i * 45), cv2.FONT_HERSHEY_SIMPLEX, 1.2, farve, 2)
    _, jpg = cv2.imencode(".jpg", cv2.resize(frame, (1280, 720)), [cv2.IMWRITE_JPEG_QUALITY, 75])
    return Response(jpg.tobytes(), mimetype="image/jpeg")


app.run(host="0.0.0.0", port=5001)
