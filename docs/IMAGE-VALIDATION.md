# Image validation

An image moves through these checks in order. Record every result in the release notes.

## Automated (CI)

* Source checks pass on the exact commit.
* pi-gen checkout matches the pinned commit.
* The compressed image and its SHA-256 checksum agree.
* The provenance manifest names the source commit, pi-gen commit, workflow run and checksum.

## Image inspection (any Linux machine)

* Partition table has a FAT boot partition and an ext4 root partition.
* `/opt/notoryx`, `/etc/notoryx/profile.json` and `/etc/systemd/system/notoryx-dashboard.service` are present.
* `notoryx-dashboard.service` is enabled; Ops demo service is installed but not enabled.
* No default password is set and SSH is off.

## Hardware (Raspberry Pi 4)

| Check | 4 GB | 2 GB |
| --- | --- | --- |
| Boots to a login prompt | | |
| Dashboard answers over an SSH tunnel | | |
| `/health` shows CPU, memory, disk, temperature | | |
| A plugged-in radio appears in `/radios` | | |
| Unplug and replug a radio, it reappears | | |
| Reboot keeps radio assignments | | |
| Boot time (power on to dashboard) | | |
| Idle memory use | | |

Leave a cell empty until it has really been tested. An image with empty cells is **not hardware validated**.
