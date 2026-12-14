# Changelog

## 0.1.1

- Pin NumPy below 2.4: newer NumPy needs an x86-64-v2 CPU and crashed on
  VMs with the CPU type kvm64 (Proxmox default).

## 0.1.0

- First version: ArUco detection in a crop of a Home Assistant camera snapshot,
  MQTT discovery (binary sensor per marker, last scan sensor, scan button),
  debounce for absence, ingress page with preview and printable markers.
