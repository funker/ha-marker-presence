# Marker Presence

Detects whether objects such as trash bins are at their usual spot, using printed
[ArUco markers](https://docs.opencv.org/4.x/d5/dae/tutorial_aruco_detection.html) and
snapshots of an existing camera. Runs fully local on the CPU, no AI model, no cloud.

## How it works

1. Every `interval` seconds (or on demand) the app fetches a snapshot of `camera`
   through Home Assistant.
2. It cuts out the detection area (`crop_*`) and searches it for markers, a second
   time with contrast enhancement for dark infrared night images.
3. Per configured marker it reports via MQTT discovery:
   - `binary_sensor.marker_presence_<name>`: `on` = marker visible.
     It turns `off` only after `absent_after` scans in a row without the marker.
   - Attributes `seen_in_last_scan`, `consecutive_misses`, `last_seen`.
   - `sensor.marker_presence_last_scan` and `button.marker_presence_scan_now`.

Requires the Mosquitto broker app and the MQTT integration.

## Markers

- Print markers from the web UI (link "print") or with `tools/marker_sheet.py`
  from the repository. Default dictionary `DICT_4X4_50`.
- Size: the black square should cover at least ~30 px in the snapshot. At 5–8 m with
  a doorbell camera, 15 cm works.
- Keep a white border of one cell around the black square.
- Use matte protection; glossy laminate reflects infrared light at night.

## Setting the detection area

By default the whole image is analysed (about 1 s per scan). To limit it, open the web UI
(sidebar "Marker Presence"), drag a rectangle on the full frame and press "Save area".
"Use full image" resets it. The values are stored as `crop_*` options.

## Scanning at specific times

Set `interval` to `0` and press `button.marker_presence_scan_now` from an automation,
or publish anything to the MQTT topic `marker_presence/scan`.
