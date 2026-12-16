# NOTORYX OS

A headless Raspberry Pi 4 operating system for MeshCore and Meshtastic mesh networking. It is built on Raspberry Pi OS Lite (ARM64, trixie) with a pinned pi-gen and managed from the BLACKOUT web dashboard.

> **Status: experimental.** Images build automatically, but none has been booted on a Raspberry Pi yet. Do not rely on it in the field.

Release images: [Notoryx-OS-Releases](https://github.com/notoryxappdev/Notoryx-OS-Releases)

## What is in the image

| Part | Where | Starts at boot |
| --- | --- | --- |
| BLACKOUT dashboard | `/opt/notoryx/dashboard`, port 8788 on localhost | Yes |
| Radio service (receive only) | `notoryx-radio.service`, status in `/run/notoryx-radio/status.json` | No (opt-in) |
| Radio assignment tool | `/usr/local/sbin/notoryx-radio-assign` | |
| NOTORYX Ops 0.1.33 | `/opt/notoryx/ops/venv`, demo on port 8484 on localhost | No (opt-in) |
| NOTORYX Gateway 0.1.0a3 (receive only, Apache-2.0) | `/opt/notoryx/gateway/venv`, settings in `/etc/notoryx/gateway.toml` | No (opt-in) |
| Firewall (nftables, incoming default deny) | `/etc/nftables.conf`, extras in `/etc/notoryx/firewall.d/` | Yes |
| Secure first boot | `notoryx-firstboot.service`, `sudo notoryx-setup`, key-only SSH in `/etc/ssh/sshd_config.d/10-notoryx.conf` | Yes |
| OS profile | `/etc/notoryx/profile.json` | |
| Build details | `/etc/notoryx/build-info` | |

The image has no default password and SSH is off. SSH only accepts keys, never passwords. Add your public key and dashboard password in Raspberry Pi Imager or by dropping two files on the card's boot partition, then finish with `sudo notoryx-setup`. See [docs/FIRST-BOOT.md](docs/FIRST-BOOT.md).

## How it fits together

```mermaid
flowchart LR
  USB[USB radios] --> D[discover.py<br/>read-only USB scan]
  D --> A[settings.py<br/>operator assignments]
  A --> MC[MeshCore USB adapter<br/>receive only]
  A --> MT[Meshtastic USB adapter<br/>receive only]
  MC --> S[radio service<br/>bounded reconnect]
  MT --> S
  S --> ST[status.json]
  D --> API[BLACKOUT dashboard<br/>/health /radios /apps]
  A --> API
  OPS[NOTORYX Ops<br/>opt-in] -.-> API
  USB --> GW[NOTORYX Gateway<br/>opt-in, receive only]
  GW --> GH[health.json]
```

Dashed lines are optional. A radio is read either by the radio service or by Gateway, never both. The live adapters are built but not yet tested with real radios; the simulator and fake ports stand in for radios in tests.

Rules the code enforces:

* MeshCore and Meshtastic are separate. Nothing is forwarded between them unless an operator opts in.
* A radio gets a protocol only when an operator assigns it. Nothing is guessed from USB IDs.
* SSH accepts keys only. Password, keyboard-interactive and root logins are refused.
* The dashboard needs a password, is read-only apart from sign in, listens on localhost only, and rejects foreign Host headers and cross-site posts.
* Services run as throwaway unprivileged users with a read-only system view.
* The firewall drops all incoming traffic except SSH (rate limited), mDNS, DHCP and needed ICMP. Forwarding is dropped.

## Radios

The radio service is off in the image. To use it, assign each USB radio to one protocol, then start the service:

```bash
sudo notoryx-radio-assign list
sudo notoryx-radio-assign set /dev/serial/by-id/usb-... meshcore
sudo systemctl enable --now notoryx-radio
```

The service only listens. On connect it sends the radio local queries (Meshtastic `want_config`, MeshCore device query and app start) that put nothing on air. It records signal levels, packet types and counts, never message text, and has no network access. The dashboard shows each radio's state, packet count, last heard time and last RSSI and SNR while the service runs.

## Dashboard

The dashboard is locked until you set its password on the Pi:

```bash
sudo notoryx-dashboard-passwd
sudo systemctl restart notoryx-dashboard
```

Then open it through an SSH tunnel and sign in:

```bash
ssh -L 8788:127.0.0.1:8788 <user>@notoryx.local
```

The password is stored as a scrypt hash in `/etc/notoryx/dashboard-auth.json` (root only). Sessions last up to 12 hours, or 1 hour idle, and end when the dashboard restarts. Five wrong passwords lock sign in for 1 minute, doubling up to 15 minutes.

| Endpoint | Returns |
| --- | --- |
| `/login` | Sign in page (POST to sign in, `/logout` to sign out) |
| `/` | BLACKOUT page |
| `/health` | Uptime, load, memory, disk, CPU temperature |
| `/radios` | USB radios and their protocol assignments |
| `/apps` | NOTORYX Ops and Gateway: not installed, installed or running |

Every endpoint except `/login` needs a signed in session.

To try the Ops demo station on a running Pi:

```bash
sudo systemctl start notoryx-ops-demo
ssh -L 8484:127.0.0.1:8484 <user>@notoryx.local
```

## Gateway

[NOTORYX Gateway](https://github.com/notoryxappdev/Notoryx-Gateway) is installed but off. It is experimental and has not been tested with real radios. In this image it only receives: nothing is transmitted and nothing is forwarded between MeshCore and Meshtastic, because bridge routes cannot be set from the settings file yet.

To try it, pick a radio that is not assigned to the radio service, add it to `/etc/notoryx/gateway.toml` (examples are in the file), then:

```bash
sudo notoryx-gateway-preflight
sudo systemctl enable --now notoryx-gateway
/opt/notoryx/gateway/venv/bin/notoryx-gateway health /run/notoryx-gateway/health.json
```

The preflight refuses a radio already assigned with `notoryx-radio-assign`, two adapters on one radio, and Bluetooth (not supported by the packaged service yet). The service runs as a throwaway unprivileged user with access to USB serial radios and to TCP radios on the local network only; it cannot reach the internet. Logs never contain message payloads (`journalctl -u notoryx-gateway`).

Gateway and its MeshCore and Meshtastic client libraries are pinned: the Gateway wheel by SHA-256 in `config/gateway.env`, the libraries by hash in `config/gateway-requirements.txt`. The image installs them offline from prebuilt wheels.

## Firewall

The firewall starts at boot and drops incoming traffic except SSH on port 22 (new connections limited to 10 a minute), mDNS for `notoryx.local`, DHCP and the ICMP that networks need. Forwarding is dropped. The dashboard and Ops are localhost only, so they need no opening.

To open another port, add a rule file and reload:

```bash
echo 'tcp dport 1883 accept' | sudo tee /etc/notoryx/firewall.d/50-mqtt.nft
sudo nft -c -f /etc/nftables.conf && sudo systemctl reload nftables
```

## Building

Images build on GitHub Actions on a native ARM64 runner (`.github/workflows/image-build.yml`) when image inputs change on `main`, on pull requests that touch the builder, or on demand. Each run uploads `notoryx-os-arm64-unvalidated` with:

* `*.img.xz` image
* `SHA256SUMS`
* `notoryx-os-provenance.json`: source commit, pi-gen tag and commit, Ops and Gateway versions and checksums, workflow run, and `hardware_validated: false`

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
| `config/` | OS profile, firewall, SSH key-only rule, pinned Ops and Gateway releases, Gateway settings |
| `dashboard/` | BLACKOUT dashboard and its APIs |
| `services/radio/` | Protocol contracts, USB discovery, assignments, simulator, reconnect supervisor |
| `services/gateway/` | Gateway preflight checks |
| `services/firstboot/` | Secure first boot: key and password import, setup status, `notoryx-setup` |
| `image-builder/` | pi-gen config, NOTORYX stage, rootfs install, artifact checks |
| `systemd/` | Service units |
| `scripts/` | Source checks, Ops and Gateway fetch and install |
| `tests/` | pytest suites and shell smoke tests |
| `docs/` | Roadmap, first boot, image validation |

## Roadmap

See [docs/PLAN.md](docs/PLAN.md). Next up: hardware testing on a Pi 4 with 4 GB and 2 GB.
