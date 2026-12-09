#!/bin/bash -e
# Copy the checked Ops wheel and installer into the image, then install inside the chroot.
install -d "${ROOTFS_DIR}/opt/notoryx/ops/staging"
install -m 0644 files/notoryx_ops-*.whl "${ROOTFS_DIR}/opt/notoryx/ops/staging/"
install -m 0755 files/install-ops.sh "${ROOTFS_DIR}/opt/notoryx/ops/staging/install-ops.sh"
