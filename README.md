# NOTORYX OS

A headless Raspberry Pi 4 operating system for MeshCore and Meshtastic mesh networking. It is built on Raspberry Pi OS Lite (ARM64, trixie) with a pinned pi-gen and managed from the BLACKOUT web dashboard.

> **Status: experimental.** Images build automatically, but none has been booted on a Raspberry Pi yet. Do not rely on it in the field.

Release images: [Notoryx-OS-Releases](https://github.com/notoryxappdev/Notoryx-OS-Releases)

## What is in the image

| Part | Where | Starts at boot |
| --- | --- | --- |
| BLACKOUT dashboard | `/opt/notoryx/dashboard`, port 8788 on localhost | Yes |
| Radio services | `/opt/notoryx/services/radio` | No |
| NOTORYX Ops 0.1.33 | `/opt/notoryx/ops/venv`, demo on port 8484 on localhost | No (opt-in) |
| OS profile | `/etc/notoryx/profile.json` | |
| Build details | `/etc/notoryx/build-info` | |

The image has no default password and SSH is off. Set a user, password and SSH key in Raspberry Pi Imager before flashing. See [docs/FIRST-BOOT.md](docs/FIRST-BOOT.md).

## How it fits together

```mermaid
flowchart LR
  USB[USB radios] --> D[discover.py<br/>read-only USB scan]
  D --> A[settings.py<br/>operator assignments]
  A --> MC[MeshCore adapter]
  A --> MT[Meshtastic adapter]
  MC --> S[supervisor.py<br/>bounded reconnect]
  MT --> S
  D --> API[BLACKOUT dashboard<br/>/health /radios /apps]
  A --> API
  OPS[NOTORYX Ops<br/>opt-in] -.-> API
  GW[NOTORYX Gateway<br/>planned] -.-> MC
  GW -.-> MT
```

Dashed lines are planned work. Live MeshCore and Meshtastic adapters and Gateway are not built yet; the simulator stands in for radios in tests.

Rules the code enforces:

* MeshCore and Meshtastic are separate. Nothing is forwarded between them unless an operator opts in.
* A radio gets a protocol only when an operator assigns it. Nothing is guessed from USB IDs.
* The dashboard is read-only, listens on localhost only and rejects foreign Host headers.
* Services run as throwaway unprivileged users with a read-only system view.

## Dashboard

Open it through an SSH tunnel:

```bash
ssh -L 8788:127.0.0.1:8788 <user>@notoryx.local
```

| Endpoint | Returns |
| --- | --- |
| `/` | BLACKOUT page |
| `/health` | Uptime, load, memory, disk, CPU temperature |
| `/radios` | USB radios and their protocol assignments |
| `/apps` | NOTORYX Ops and Gateway: not installed, installed or running |

To try the Ops demo station on a running Pi:

```bash
sudo systemctl start notoryx-ops-demo
ssh -L 8484:127.0.0.1:8484 <user>@notoryx.local
```

## Building

Images build on GitHub Actions on a native ARM64 runner (`.github/workflows/image-build.yml`) when image inputs change on `main`, on pull requests that touch the builder, or on demand. Each run uploads `notoryx-os-arm64-unvalidated` with:

* `*.img.xz` image
* `SHA256SUMS`
* `notoryx-os-provenance.json`: source commit, pi-gen tag and commit, Ops version and checksum, workflow run, and `hardware_validated: false`

To build yourself you need Linux with Docker:

```bash
image-builder/build.sh
```

pi-gen is pinned in `image-builder/config`. The build stops if the checkout does not match the pinned commit.

## Development

```bash
scripts/check-source.sh
```

Runs shellcheck, Python compile, JSON checks, pytest and the root filesystem smoke test. CI runs the same script on every pull request.

| Folder | Contents |
| --- | --- |
| `config/` | OS profile, pinned Ops release |
| `dashboard/` | BLACKOUT dashboard and its APIs |
| `services/radio/` | Protocol contracts, USB discovery, assignments, simulator, reconnect supervisor |
| `image-builder/` | pi-gen config, NOTORYX stage, rootfs install, artifact checks |
| `systemd/` | Service units |
| `scripts/` | Source checks, Ops fetch and install |
| `tests/` | pytest suites and shell smoke tests |
| `docs/` | Roadmap, first boot, image validation |

## Roadmap

See [docs/PLAN.md](docs/PLAN.md). Next up: live MeshCore and Meshtastic adapters, Gateway packaging, secure first boot, then hardware testing on a Pi 4 with 4 GB and 2 GB.
