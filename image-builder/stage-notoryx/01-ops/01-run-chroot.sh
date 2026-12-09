#!/bin/bash -e
/opt/notoryx/ops/staging/install-ops.sh /opt/notoryx/ops/staging/notoryx_ops-*.whl /opt/notoryx/ops
rm -rf /opt/notoryx/ops/staging
