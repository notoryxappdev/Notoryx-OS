#!/bin/bash -e
# Runs inside the pi-gen build with ROOTFS_DIR set by pi-gen.
NOTORYX_SOURCE_COMMIT="${NOTORYX_SOURCE_COMMIT:-unknown}" \
NOTORYX_BUILD_TIME="${NOTORYX_BUILD_TIME:-}" \
	files/notoryx/image-builder/install-rootfs.sh "${ROOTFS_DIR}"
