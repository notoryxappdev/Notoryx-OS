# First boot

NOTORYX OS ships with **no default password** and **SSH turned off**.

## Recommended setup

1. Flash the image with Raspberry Pi Imager.
2. In Imager's OS customisation, set:
   * a username and a strong password,
   * the hostname,
   * Wi-Fi details if you are not using Ethernet,
   * SSH on, with **public key authentication only**, and paste your public key.
3. Boot the Pi and wait a couple of minutes for the first boot to finish.

If you skip customisation, the image starts the Raspberry Pi first boot wizard on the console, which needs a keyboard and screen.

## Reaching the dashboard

The dashboard has no password at first, so it stays locked. Set one on the Pi (at least 12 characters):

```bash
sudo notoryx-dashboard-passwd
sudo systemctl restart notoryx-dashboard
```

The BLACKOUT dashboard listens on `127.0.0.1:8788` only, so it is never exposed to the network. Open it through an SSH tunnel and sign in:

```bash
ssh -L 8788:127.0.0.1:8788 <user>@<hostname>.local
```

Then browse to http://127.0.0.1:8788 on your own computer.

## Radios

Plug in your radios and open the Radios panel. Each one shows as unassigned until you choose MeshCore or Meshtastic for it. Radio services never start on their own.

## Gateway

NOTORYX Gateway is installed but off, and has no radios set up. It only receives. See the Gateway section of the README to try it with a radio the radio service is not using.

## Firewall

The firewall is on from the first boot. It lets in SSH, mDNS (so `<hostname>.local` works), DHCP and ICMP, and drops everything else. If you turned SSH on in Imager, it keeps working. See the README for adding rules.
