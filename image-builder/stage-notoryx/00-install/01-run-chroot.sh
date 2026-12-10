#!/bin/bash -e
# Runs inside the image. Turn on the firewall at boot.
systemctl enable nftables.service
