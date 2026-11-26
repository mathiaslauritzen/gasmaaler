# Laver en ny reference ud fra kameraets nuværende placering.
# Brug den, når kameraet er flyttet (fx ny holder), og sigtet viser grønt.
# Stop sigte.py først (control + C).
import cv2, json, sys
import maal

if len(sys.argv) > 1:
    fil = sys.argv[1]
    billede = cv2.imread(fil)
else:
    fil, billede = maal.tag_billede()

cfg = maal.find_hjul(billede)
score = cfg["match"]["score"] if cfg["match"] else 1.0
m3, hjul = maal.aflaes(billede, cfg)
print(f"Billede: {fil}")
print(f"Fundet: match {score:.2f}, aflæst {m3:.3f} m³ [{hjul}]")
if score < maal.MIN_MATCH or hjul.startswith("~"):
    sys.exit("Kan ikke finde hjulene sikkert – stil kameraet med sigte.py først.")

# Gem de fundne firkanter som de nye faste placeringer
ny = {"x": cfg["x"], "y": cfg["y"], "bredde": cfg["bredde"], "hoejde": cfg["hoejde"]}

# Ny reference: området omkring de 8 hjul (inkl. den røde ramme)
m = 30
x0, y0 = max(ny["x"][0] - m, 0), max(ny["y"] - m, 0)
x1, y1 = ny["x"][-1] + ny["bredde"] + m, ny["y"] + ny["hoejde"] + m
cv2.imwrite("reference.png", cv2.cvtColor(billede[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY))
ny["reference"] = {"x": x0, "y": y0}
json.dump(ny, open("cifre.json", "w"), indent=2)

# Kontrolbillede med firkanterne
for x in ny["x"]:
    cv2.rectangle(billede, (x, ny["y"]), (x + ny["bredde"], ny["y"] + ny["hoejde"]), (0, 255, 0), 3)
cv2.imwrite("kontrol.jpg", billede)

tjek = maal.find_hjul(cv2.imread(fil))["match"]["score"]
print(f"Ny reference gemt. Match nu: {tjek:.2f} (før {score:.2f})")
