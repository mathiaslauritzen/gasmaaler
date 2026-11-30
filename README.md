# Gasmåler-tracker

En Raspberry Pi med webcam aflæser en gammel gasmåler (IGA AT-8M) hvert minut,
gemmer forbruget og viser det på et dashboard sammen med pris og gulvvarme (Wavin Sentio).

## Installation (ny Pi eller forfra)

```bash
git clone https://github.com/mathiaslauritzen/gasmaaler.git ~/gasmaaler
cd ~/gasmaaler
./install.sh
```

Gulvvarme (valgfrit):
```bash
cp wavin.example.json wavin.json
nano wavin.json        # skriv dit Wavin-login
chmod 600 wavin.json
```

## Daglig brug

| Hvad | Kommando (i `~/gasmaaler`) |
|---|---|
| Dashboard | http://gasmaaler.local:5000 |
| Varmepumpe-beregner | http://gasmaaler.local:5000/varmepumpe |
| Hent nyeste kode | `./opdater.sh` |
| Se seneste aflæsninger | `tail -5 log.txt` |
| Stil kameraet (live) | `venv/bin/python3 sigte.py` → http://gasmaaler.local:5001, stop med control + C |
| Ny reference efter stor flytning | `venv/bin/python3 kalibrer.py` (når sigtet viser grønt) |
| Prisberegning i terminalen | `venv/bin/python3 pris.py` |
| Genberegn alle aflæsninger | `venv/bin/python3 genberegn.py` |

Den automatiske aflæsning springer selv over, mens sigtet kører – ingen pause nødvendig.

## Sådan virker det

- `maal.py` – tager billede, finder tal-hjulene (referencebillede, tåler flytning/zoom),
  aflæser med to AI-modeller fra AI-on-the-edge, frasorterer uskarpe/urealistiske tal, gemmer i `gas.db`.
- `wavin_hent.py` – henter rumtemperaturer fra Wavin Sentio hvert 5. minut (kun læsning).
- `dashboard.py` + `dashboard.html` – webside med nøgletal, pris og grafer.
- `varmepumpe.html` – hvad en luft-til-vand varmepumpe ville have kostet i stedet for gas.
- `vejr_hent.py` – henter udetemperatur for Virum fra Open-Meteo hver time (målt + 7 dages udsigt).
- `hus.json` – husets data til varmeanalysen (kWh pr. m³ gas, kedlens virkningsgrad, dimensionerende temperatur).
- Dashboardets afsnit "Varme & vejr" beregner husets varmetab (W/K) og varmebehov ved −12 °C ud fra
  gasforbrug, ude- og indetemperatur – grundlag for at dimensionere en luft/vand-varmepumpe.
- `pris.json` – din gaspris inkl. moms (opdatér når Andel-prisen skifter).
- `cifre.json` + `reference.png` – hvor tal-hjulene sidder (laves af `kalibrer.py`).
