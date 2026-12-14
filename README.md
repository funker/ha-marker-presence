# Marker Presence – Home Assistant app

Detects whether objects (for example trash bins) are at their usual spot by looking for
printed ArUco markers in camera snapshots. Local, CPU only, no AI model, no cloud.
Results show up in Home Assistant as binary sensors via MQTT discovery.

| App | Description |
|-----|-------------|
| [Marker Presence](marker_presence/) | ArUco marker detection on camera snapshots |

## Installation

**From this repository:** Settings → Apps → App store → ⋮ → Repositories →
add `https://github.com/funker/ha-marker-presence`.
(While the repository is private, Home Assistant cannot read it. Use the local way below.)

**Local app (for testing):** copy the folder `marker_presence/` to `/addons/marker_presence/`
on Home Assistant (Samba or SSH app), then App store → ⋮ → Check for updates.
The app appears under "Local apps". The first install builds the image on the device.

Details: [marker_presence/DOCS.md](marker_presence/DOCS.md)

## Printable markers

```
pip install opencv-python-headless reportlab
python3 tools/marker_sheet.py markers.pdf "1=Restmüll" "2=Bio" "3=Wertstoff" "4=Papier"
```
