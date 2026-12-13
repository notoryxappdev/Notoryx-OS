# First boot

NOTORYX OS ships with **no default password** and **SSH off**. SSH only ever accepts **keys**: a password login is refused, even if you turn one on in Raspberry Pi Imager.

Setup is finished when the Pi has:

* an operator account,
* your SSH public key,
* a dashboard password.

Until then, the console login screen and the login message say what is missing, and so does `notoryx-setup-status.txt` on the card's boot partition.

## 1. Flash the card

Use Raspberry Pi Imager. In OS customisation, set:

* a username and a strong password (used on the console and for `sudo`, never for SSH),
* the hostname,
* Wi-Fi details if you are not using Ethernet,
* SSH on with **public key authentication only**, and paste your public key.

If you set SSH up that way, skip to step 3.

## 2. Or add your key and dashboard password from any computer

After flashing, the card's small **bootfs** partition shows up on Windows, macOS and Linux. Make a folder called `notoryx` on it and put in:

| File | Contents |
| --- | --- |
| `notoryx/authorized_keys` | Your **public** key, one per line, as in `~/.ssh/id_ed25519.pub` |
| `notoryx/dashboard-password` | The dashboard password, at least 12 characters, on one line |

On boot the Pi adds the keys to the operator account, turns SSH on, saves the dashboard password as a hash, and **deletes both files**. The password file is deleted even if the password is refused, so plain text never stays on the card.

Only put the `.pub` file on the card. A private key found there is deleted without being used, and you should treat it as exposed.

You still need an operator account: set one in Imager, or finish the console first boot wizard (it needs a keyboard and screen). Keys wait on the card until an account exists; after using the wizard, reboot once so the Pi picks them up.

## 3. Boot and check

Boot the Pi and wait a couple of minutes. Then:

```bash
ssh <user>@<hostname>.local
sudo notoryx-setup --status
```

If you cannot get in, put the card in your computer and read `notoryx-setup-status.txt` on the boot partition.

## 4. Finish with notoryx-setup

`sudo notoryx-setup` walks through whatever is still missing. It can add another public key and set the dashboard password:

```bash
sudo notoryx-setup
```

To change the dashboard password later:

```bash
sudo notoryx-dashboard-passwd
sudo systemctl restart notoryx-dashboard
```

## Reaching the dashboard

The BLACKOUT dashboard listens on `127.0.0.1:8788` only, so it is never exposed to the network. Open it through an SSH tunnel and sign in:

```bash
ssh -L 8788:127.0.0.1:8788 <user>@<hostname>.local
```

Then browse to http://127.0.0.1:8788 on your own computer.

## How SSH is locked down

`/etc/ssh/sshd_config.d/10-notoryx.conf` turns off password, keyboard-interactive and root logins, and allows public keys only. sshd keeps the first value it reads, and this file is read before Imager's `50-cloud-init.conf` and the main `sshd_config`, so it wins.

`notoryx-firstboot.service` runs at every boot, after accounts are created and before SSH and the dashboard start. It only changes something when it finds files in `notoryx/` on the boot partition.

## Radios

Plug in your radios and open the Radios panel. Each one shows as unassigned until you choose MeshCore or Meshtastic for it. Radio services never start on their own.

## Gateway

NOTORYX Gateway is installed but off, and has no radios set up. It only receives. See the Gateway section of the README to try it with a radio the radio service is not using.

## Firewall

The firewall is on from the first boot. It lets in SSH, mDNS (so `<hostname>.local` works), DHCP and ICMP, and drops everything else. See the README for adding rules.
