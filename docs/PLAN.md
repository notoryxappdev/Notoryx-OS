# NOTORYX OS roadmap

NOTORYX OS is a headless Raspberry Pi 4 operating system for running MeshCore and Meshtastic radios, managed from the BLACKOUT web dashboard.

## Targets

| Item | Target |
| --- | --- |
| Board | Raspberry Pi 4 Model B |
| RAM | 4 GB reference, 2 GB minimum |
| Storage | 32 GB microSD or larger |
| Architecture | ARM64 (AArch64) |
| Base | Raspberry Pi OS Lite, built with a pinned pi-gen revision |
| Services | systemd |
| Dashboard | BLACKOUT, port 8788, localhost only (reach it over an SSH tunnel) |
| Protocols | MeshCore and Meshtastic, kept separate |
| Profiles | Gateway, Operations, Developer (see `config/profile.json`) |

## Ground rules

* MeshCore and Meshtastic each get their own adapter, settings, identity and trust boundary.
* Cross-protocol forwarding, outside telemetry sharing and radio services are all off by default.
* A USB device gets a protocol only when an operator assigns one. Nothing is guessed from USB IDs.
* Every image states the exact pi-gen revision and source commit it was built from, with SHA-256 checksums.
* No image is called hardware tested until it has booted on a real Raspberry Pi 4 and the results are written down.

## Milestones

1. Foundation: repository, CI, OS profile, roadmap.
2. Radio services: protocol contracts, USB discovery, assignments, simulator, bounded reconnect supervisor.
3. Dashboard: health, radio inventory and app status APIs.
4. Image builder: pinned pi-gen, custom NOTORYX stage, root filesystem install, systemd units.
5. Remote ARM64 image builds with checksums and a provenance manifest.
6. NOTORYX Ops: wheel build, install into the image, opt-in demo service.
7. NOTORYX Gateway: Apache-2.0 licence, opt-in packaging, protocol adapters.
8. Security: first boot setup, key-only SSH, firewall, dashboard sign-in. (Done in source, not yet tested on hardware.)
9. Hardware validation on Pi 4 (4 GB and 2 GB) and the first alpha release.

## Release stages

Experimental alpha, then beta, release candidate and stable.

| Gate | Needed before release |
| --- | --- |
| Experimental alpha | Source checks green, image builds remotely, checksums and provenance published, clearly marked as not hardware tested. |
| Alpha | Boots on a Pi 4 (4 GB), dashboard reachable over SSH tunnel, radio inventory shows a plugged-in radio. |
| Beta | Live MeshCore and Meshtastic adapters, Ops installed, 2 GB Pi tested, reboot and unplug tests pass, secure first boot. |
| Release candidate | Update and recovery tested, resource use measured, release notes complete, no known blocking bugs. |
| Stable | Release candidate used in the field with no blocking issues. |
