# Genberegner alle gasaflæsninger ud fra de gemte billeder.
# Gulvvarme-data (tabellen "rum") røres ikke.
import glob, os, sqlite3, cv2
from datetime import datetime
import maal

db = sqlite3.connect(maal.DB)
db.execute("DROP TABLE IF EXISTS maalinger_gammel")
try:
    db.execute("ALTER TABLE maalinger RENAME TO maalinger_gammel")  # backup
except sqlite3.OperationalError:
    pass
db.commit()
db.close()

for fil in sorted(glob.glob("billeder/*.jpg")):
    tid = datetime.strptime(os.path.basename(fil)[:15], "%Y%m%d_%H%M%S")
    maal.behandl(tid, fil, cv2.imread(fil))
