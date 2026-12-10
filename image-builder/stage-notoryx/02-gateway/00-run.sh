#!/bin/bash -e
# Copy the checked Gateway wheel, locked libraries and installer into the image.
install -d "${ROOTFS_DIR}/opt/notoryx/gateway/staging"
cp -R files/gateway/. "${ROOTFS_DIR}/opt/notoryx/gateway/staging/"
install -m 0755 files/install-gateway.sh "${ROOTFS_DIR}/opt/notoryx/gateway/staging/install-gateway.sh"
