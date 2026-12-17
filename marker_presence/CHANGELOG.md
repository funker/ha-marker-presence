# Changelog

## 0.4.1

- Fix: after a restart without any visible marker (e.g. at night) all markers were
  published as absent. Their retained state is now kept until a usable scan.
- Default `absent_after` raised to 3 (fewer short false "absent" states).

## 0.4.0

- Scans without any visible marker (e.g. darkness) no longer turn markers absent;
  states are kept (option `require_any_marker`, default on).
- New diagnostic sensor `binary_sensor.marker_presence_image_usable`.

## 0.3.0

- Detection area can be drawn with the mouse on the preview in the web UI and is
  saved to the app options (needs Supervisor API access).
- New default: analyse the full image (all area options 0).
- Fix: the full-frame preview showed the enlarged detection area instead of the whole image.

## 0.2.0

- Better detection of small and tilted markers: tuned detector parameters and an
  extra pass on the detection area upscaled (option `upscale`, default 2).
- Default detection area extended to the right image edge.

## 0.1.1

- Pin NumPy below 2.4: newer NumPy needs an x86-64-v2 CPU and crashed on
  VMs with the CPU type kvm64 (Proxmox default).

## 0.1.0

- First version: ArUco detection in a crop of a Home Assistant camera snapshot,
  MQTT discovery (binary sensor per marker, last scan sensor, scan button),
  debounce for absence, ingress page with preview and printable markers.
