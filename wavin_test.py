# Tester forbindelsen til Wavin Sentio via skyen (samme login som appen).
# Læser KUN data – ændrer intet på gulvvarmen.
import json
from wavinsentio.wavinsentio import WavinSentio

login = json.load(open("wavin.json"))
api = WavinSentio(login["email"], login["password"])

for enhed in api.get_devices():
    sentio = api.get_device(enhed.name).lastConfig.sentio
    print(f"Styring: {sentio.titlePersonalized or sentio.title}  ({enhed.name})")
    print(f"Firmware: {enhed.firmwareInstalled}")
    for ude in sentio.outdoorTemperatureSensors:
        print(f"Udetemperatur: {ude.outdoorTemperature} °C")
    print()
    print(f"{'Rum':<22}{'Luft':>7}{'Gulv':>7}{'Ønsket':>8}{'Fugt':>6}  Status")
    for rum in sentio.rooms:
        navn = rum.titlePersonalized or rum.title or f"Rum {rum.id}"
        print(f"{navn:<22}{rum.airTemperature or 0:>7.1f}{rum.floorTemperature or 0:>7.1f}"
              f"{rum.setpointTemperature or 0:>8.1f}{rum.humidity or 0:>6.0f}  {rum.temperatureState}")
