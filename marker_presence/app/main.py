"""Marker Presence: detects printed ArUco markers in camera snapshots and
reports per marker whether it is visible, via MQTT discovery to Home Assistant."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
import paho.mqtt.client as mqtt

OPTIONS_FILE = os.environ.get("MP_OPTIONS", "/data/options.json")
SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN")
DEV_SNAPSHOT = os.environ.get("MP_DEV_SNAPSHOT")  # local testing: read image from file
INGRESS_PORT = int(os.environ.get("MP_PORT", "8099"))
INGRESS_PEER = "172.30.32.2"  # Supervisor ingress proxy
PREFIX = "marker_presence"
DEVICE = {
    "identifiers": [PREFIX],
    "name": "Marker Presence",
    "manufacturer": "ha-marker-presence",
    "model": "ArUco / OpenCV",
}

log = logging.getLogger(PREFIX)


def slugify(text: str) -> str:
    text = text.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_") or "marker"


def load_options() -> dict:
    with open(OPTIONS_FILE, encoding="utf-8") as f:
        opts = json.load(f)
    logging.basicConfig(
        level=getattr(logging, str(opts.get("log_level") or "info").upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    return opts


def supervisor_get(path: str) -> bytes:
    req = urllib.request.Request(
        f"http://supervisor{path}", headers={"Authorization": f"Bearer {SUPERVISOR_TOKEN}"}
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read()


def supervisor_post(path: str, payload: dict) -> bytes:
    req = urllib.request.Request(
        f"http://supervisor{path}",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {SUPERVISOR_TOKEN}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read()


def mqtt_settings() -> dict:
    if SUPERVISOR_TOKEN:
        return json.loads(supervisor_get("/services/mqtt"))["data"]
    return {  # local testing
        "host": os.environ.get("MP_MQTT_HOST", "127.0.0.1"),
        "port": int(os.environ.get("MP_MQTT_PORT", "1883")),
        "username": os.environ.get("MP_MQTT_USER"),
        "password": os.environ.get("MP_MQTT_PASS"),
        "ssl": False,
    }


class Detector:
    def __init__(self, opts: dict):
        self.opts = opts
        dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, opts["dictionary"]))
        params = cv2.aruco.DetectorParameters()
        params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        # Tuned for small markers (20-40 px) seen at a distance through a fisheye lens.
        params.adaptiveThreshWinSizeMin = 3
        params.adaptiveThreshWinSizeMax = 53
        params.adaptiveThreshWinSizeStep = 4
        params.minMarkerPerimeterRate = 0.01
        params.perspectiveRemovePixelPerCell = 8
        params.perspectiveRemoveIgnoredMarginPerCell = 0.2
        self.dictionary = dictionary
        self.detector = cv2.aruco.ArucoDetector(dictionary, params)
        self.clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        self.frame_size: tuple[int, int] | None = None

    def snapshot(self) -> np.ndarray:
        if DEV_SNAPSHOT:
            data = open(DEV_SNAPSHOT, "rb").read()
        else:
            data = supervisor_get(f"/core/api/camera_proxy/{self.opts['camera']}")
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise RuntimeError("snapshot could not be decoded")
        return img

    def crop_box(self, img: np.ndarray) -> tuple[int, int, int, int]:
        h, w = img.shape[:2]
        x, y = min(self.opts["crop_x"], w - 1), min(self.opts["crop_y"], h - 1)
        cw = self.opts["crop_width"] or w - x
        ch = self.opts["crop_height"] or h - y
        return x, y, min(cw, w - x), min(ch, h - y)

    def detect(self, img: np.ndarray):
        """Returns (found ids, annotated crop, full preview with crop box)."""
        self.frame_size = (img.shape[1], img.shape[0])
        x, y, w, h = self.crop_box(img)
        roi = img[y : y + h, x : x + w]
        found: dict[int, np.ndarray] = {}
        # Passes: original and 2x upscaled (small, foreshortened markers), each also with
        # local contrast enhancement (dark IR night images). Corners are kept in roi pixels.
        for scale in (1, self.opts.get("upscale", 2)):
            scaled = roi if scale == 1 else cv2.resize(roi, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            for gray in (scaled, self.clahe.apply(scaled)):
                corners, ids, _ = self.detector.detectMarkers(gray)
                if ids is not None:
                    for c, i in zip(corners, ids.flatten()):
                        found.setdefault(int(i), c / scale)
        annotated = cv2.cvtColor(roi, cv2.COLOR_GRAY2BGR)
        if found:
            cv2.aruco.drawDetectedMarkers(
                annotated,
                list(found.values()),
                np.array(list(found.keys()), dtype=np.int32).reshape(-1, 1),
            )
        preview = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        cv2.rectangle(preview, (x, y), (x + w, y + h), (0, 200, 255), 6)
        scale = 960 / preview.shape[1]
        preview = cv2.resize(preview, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return set(found), annotated, preview

    def marker_png(self, marker_id: int) -> bytes:
        img = cv2.aruco.generateImageMarker(self.dictionary, marker_id, 600)
        img = cv2.copyMakeBorder(img, 100, 100, 100, 100, cv2.BORDER_CONSTANT, value=255)
        return cv2.imencode(".png", img)[1].tobytes()


class App:
    def __init__(self):
        self.opts = load_options()
        self.markers = {int(m["id"]): m["name"] for m in self.opts["markers"]}
        self.detector = Detector(self.opts)
        self.trigger = threading.Event()
        self.lock = threading.Lock()
        self.misses = {mid: 0 for mid in self.markers}
        self.present = {mid: None for mid in self.markers}
        self.last_seen: dict[int, str | None] = {mid: None for mid in self.markers}
        self.last_scan: str | None = None
        self.usable: bool | None = None
        self.last_error: str | None = None
        self.images: dict[str, bytes] = {}
        self.client: mqtt.Client | None = None

    # ---------- MQTT ----------
    def topic(self, *parts) -> str:
        return "/".join((PREFIX, *map(str, parts)))

    def publish_discovery(self):
        c = self.client
        avail = self.topic("status")
        for mid, name in self.markers.items():
            uid = f"{PREFIX}_{mid}"
            c.publish(
                f"homeassistant/binary_sensor/{uid}/config",
                json.dumps({
                    "name": name,
                    "unique_id": uid,
                    "default_entity_id": f"binary_sensor.{PREFIX}_{slugify(name)}",
                    "state_topic": self.topic(mid, "state"),
                    "json_attributes_topic": self.topic(mid, "attributes"),
                    "availability_topic": avail,
                    "icon": "mdi:qrcode-scan",
                    "device": DEVICE,
                }),
                retain=True,
            )
        c.publish(
            f"homeassistant/sensor/{PREFIX}_last_scan/config",
            json.dumps({
                "name": "Last scan",
                "unique_id": f"{PREFIX}_last_scan",
                "default_entity_id": f"sensor.{PREFIX}_last_scan",
                "state_topic": self.topic("last_scan"),
                "device_class": "timestamp",
                "entity_category": "diagnostic",
                "availability_topic": avail,
                "device": DEVICE,
            }),
            retain=True,
        )
        c.publish(
            f"homeassistant/binary_sensor/{PREFIX}_usable/config",
            json.dumps({
                "name": "Image usable",
                "unique_id": f"{PREFIX}_usable",
                "default_entity_id": f"binary_sensor.{PREFIX}_image_usable",
                "state_topic": self.topic("usable"),
                "entity_category": "diagnostic",
                "availability_topic": avail,
                "icon": "mdi:image-check",
                "device": DEVICE,
            }),
            retain=True,
        )
        c.publish(
            f"homeassistant/button/{PREFIX}_scan/config",
            json.dumps({
                "name": "Scan now",
                "unique_id": f"{PREFIX}_scan",
                "default_entity_id": f"button.{PREFIX}_scan_now",
                "command_topic": self.topic("scan"),
                "availability_topic": avail,
                "icon": "mdi:camera",
                "device": DEVICE,
            }),
            retain=True,
        )

    def connect_mqtt(self):
        s = mqtt_settings()
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=PREFIX)
        if s.get("username"):
            c.username_pw_set(s["username"], s.get("password"))
        if s.get("ssl"):
            c.tls_set()
        c.will_set(self.topic("status"), "offline", retain=True)

        def on_connect(client, _userdata, _flags, reason, _props):
            log.info("MQTT connected (%s)", reason)
            client.publish(self.topic("status"), "online", retain=True)
            self.publish_discovery()
            client.subscribe(self.topic("scan"))
            client.subscribe("homeassistant/status")

        def on_message(_client, _userdata, msg):
            if msg.topic == "homeassistant/status" and msg.payload == b"online":
                self.publish_discovery()
            elif msg.topic == self.topic("scan"):
                self.trigger.set()

        c.on_connect, c.on_message = on_connect, on_message
        c.reconnect_delay_set(5, 120)
        c.connect_async(s["host"], int(s["port"]))
        c.loop_start()
        self.client = c

    # ---------- Scan ----------
    def scan(self):
        with self.lock:
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            try:
                img = self.detector.snapshot()
                found, annotated, preview = self.detector.detect(img)
            except Exception as err:  # keep running, report in UI/log
                self.last_error = f"{now}: {err}"
                log.error("Scan failed: %s", err)
                return
            self.last_error = None
            self.last_scan = now
            if annotated.shape[1] > 1280:  # keep the web UI light
                k = 1280 / annotated.shape[1]
                annotated = cv2.resize(annotated, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            self.images["crop.jpg"] = cv2.imencode(".jpg", annotated)[1].tobytes()
            self.images["preview.jpg"] = cv2.imencode(".jpg", preview)[1].tobytes()
            unknown = found - set(self.markers)
            if unknown:
                log.info("Unconfigured marker ids seen: %s", sorted(unknown))
            # A scan in which no configured marker is visible at all (darkness, fog, camera
            # blocked) says nothing about single markers: keep their state unchanged.
            usable = bool(found & set(self.markers)) or not self.opts.get("require_any_marker", True)
            self.usable = usable
            if self.client:
                self.client.publish(self.topic("usable"), "ON" if usable else "OFF", retain=True)
            for mid in self.markers:
                if mid in found:
                    self.misses[mid] = 0
                    self.present[mid] = True
                    self.last_seen[mid] = now
                elif not usable:
                    pass
                else:
                    self.misses[mid] += 1
                    # Debounce: only absent after N consecutive misses (people walking by etc.)
                    if self.misses[mid] >= self.opts["absent_after"] or self.present[mid] is None:
                        self.present[mid] = False
                if self.client and self.present[mid] is not None:
                    # None = unknown since start (e.g. restarted in the dark): keep the retained state.
                    self.client.publish(self.topic(mid, "state"), "ON" if self.present[mid] else "OFF", retain=True)
                    self.client.publish(
                        self.topic(mid, "attributes"),
                        json.dumps({
                            "marker_id": mid,
                            "seen_in_last_scan": mid in found,
                            "consecutive_misses": self.misses[mid],
                            "last_seen": self.last_seen[mid],
                        }),
                        retain=True,
                    )
            if self.client:
                self.client.publish(self.topic("last_scan"), now, retain=True)
            log.info("Scan: found %s", sorted(found))

    def loop(self):
        interval = self.opts["interval"]
        while True:
            self.scan()
            # interval 0 = scan only on demand (button / MQTT / web UI)
            self.trigger.wait(interval if interval > 0 else None)
            self.trigger.clear()

    def set_area(self, x: int, y: int, w: int, h: int):
        """Changes the detection area from the web UI and stores it in the app options."""
        self.opts.update(crop_x=max(0, x), crop_y=max(0, y), crop_width=max(0, w), crop_height=max(0, h))
        if SUPERVISOR_TOKEN:
            stored = {k: v for k, v in self.opts.items()}
            supervisor_post("/addons/self/options", {"options": stored})
        log.info("Detection area set to x=%s y=%s w=%s h=%s", x, y, w, h)
        self.trigger.set()

    # ---------- Ingress web UI ----------
    def page(self) -> bytes:
        rows = "".join(
            f"<tr><td>{mid}</td><td>{name}</td>"
            f"<td class='{'on' if self.present[mid] else 'off'}'>"
            f"{'present' if self.present[mid] else 'absent' if self.present[mid] is False else '–'}</td>"
            f"<td>{self.last_seen[mid] or '–'}</td>"
            f"<td><a href='marker/{mid}.png' target='_blank'>print</a></td></tr>"
            for mid, name in self.markers.items()
        )
        err = f"<p class='err'>{self.last_error}</p>" if self.last_error else ""
        fw, fh = self.detector.frame_size or (0, 0)
        o = self.opts
        area = (
            "full image"
            if not (o["crop_x"] or o["crop_y"] or o["crop_width"] or o["crop_height"])
            else f"x={o['crop_x']}, y={o['crop_y']}, width={o['crop_width'] or 'to edge'}, height={o['crop_height'] or 'to edge'}"
        )
        stamp = int(time.time())
        return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Marker Presence</title>
<style>body{{font-family:system-ui,sans-serif;margin:16px;color:#222}}table{{border-collapse:collapse}}
td,th{{padding:4px 10px;border-bottom:1px solid #ddd;text-align:left}}.on{{color:#1a7f37;font-weight:600}}
.off{{color:#b42318;font-weight:600}}.err{{color:#b42318}}img{{max-width:100%;border:1px solid #ccc;margin:6px 0}}
button{{padding:6px 14px}}</style></head><body>
<h2>Marker Presence</h2>
<p>Camera <code>{self.opts['camera']}</code> · last scan {self.last_scan or '–'}
{'' if self.usable is not False else "· <span class='off'>image not usable (no marker visible), states kept</span>"} ·
<form method="post" action="scan" style="display:inline"><button>Scan now</button></form></p>{err}
<table><tr><th>ID</th><th>Name</th><th>State</th><th>Last seen</th><th>Marker</th></tr>{rows}</table>
<h3>Detection area</h3><img src="crop.jpg?{stamp}" alt="no scan yet">
<h3>Full frame (orange = detection area)</h3>
<p>Drag a rectangle on the image to set the detection area, then save. Current: {area}</p>
<div id="wrap" style="position:relative;display:inline-block;max-width:100%">
<img id="pv" src="preview.jpg?{stamp}" alt="no scan yet" style="display:block">
<div id="sel" style="position:absolute;border:2px dashed #1f6feb;display:none;pointer-events:none"></div></div>
<p><button id="save" disabled>Save area</button> <button id="full">Use full image</button> <span id="msg"></span></p>
<script>
const FW={fw},FH={fh};let a=null,s=null;const pv=document.getElementById('pv'),sel=document.getElementById('sel');
function pos(e){{const r=pv.getBoundingClientRect();return [Math.max(0,Math.min(e.clientX-r.left,r.width)),Math.max(0,Math.min(e.clientY-r.top,r.height))];}}
pv.addEventListener('mousedown',e=>{{e.preventDefault();a=pos(e);s=null;}});
window.addEventListener('mousemove',e=>{{if(!a)return;const b=pos(e);s=[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.abs(b[0]-a[0]),Math.abs(b[1]-a[1])];
Object.assign(sel.style,{{display:'block',left:s[0]+'px',top:s[1]+'px',width:s[2]+'px',height:s[3]+'px'}});}});
window.addEventListener('mouseup',()=>{{a=null;document.getElementById('save').disabled=!(s&&s[2]>10&&s[3]>10);}});
function send(v){{fetch('area',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(v)}})
.then(r=>{{document.getElementById('msg').textContent=r.ok?'Saved, scanning…':'Error '+r.status;if(r.ok)setTimeout(()=>location.reload(),4000);}});}}
document.getElementById('save').onclick=()=>{{const k=FW/pv.getBoundingClientRect().width;send({{x:Math.round(s[0]*k),y:Math.round(s[1]*k),w:Math.round(s[2]*k),h:Math.round(s[3]*k)}});}};
document.getElementById('full').onclick=()=>send({{x:0,y:0,w:0,h:0}});
</script>
</body></html>""".encode()

    def serve(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def allowed(self) -> bool:
                if SUPERVISOR_TOKEN and self.client_address[0] != INGRESS_PEER:
                    self.send_error(403)
                    return False
                return True

            def send(self, body: bytes, ctype: str, status: int = 200):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if not self.allowed():
                    return
                path = self.path.split("?")[0].rstrip("/").rsplit("/", 2)
                name = path[-1]
                if name in app.images:
                    self.send(app.images[name], "image/jpeg")
                elif len(path) >= 2 and path[-2] == "marker" and name.endswith(".png"):
                    try:
                        self.send(app.detector.marker_png(int(name[:-4])), "image/png")
                    except ValueError:
                        self.send_error(404)
                else:
                    self.send(app.page(), "text/html; charset=utf-8")

            def do_POST(self):
                if not self.allowed():
                    return
                path = self.path.split("?")[0]
                if path.endswith("/area"):
                    try:
                        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                        app.set_area(*(int(body[k]) for k in ("x", "y", "w", "h")))
                    except Exception as err:
                        log.error("Setting area failed: %s", err)
                        self.send(str(err).encode(), "text/plain", 400)
                        return
                    self.send(b"ok", "text/plain")
                    return
                if path.endswith("/scan"):
                    app.trigger.set()
                    time.sleep(3)
                self.send_response(303)
                self.send_header("Location", "./")
                self.end_headers()

        ThreadingHTTPServer(("0.0.0.0", INGRESS_PORT), Handler).serve_forever()

    def run(self):
        log.info("Marker Presence starting, %d markers, interval %ss", len(self.markers), self.opts["interval"])
        threading.Thread(target=self.serve, daemon=True).start()
        try:
            self.connect_mqtt()
        except Exception as err:
            log.error("MQTT setup failed: %s", err)
        self.loop()


if __name__ == "__main__":
    App().run()
