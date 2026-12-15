#!/bin/bash -e
# Offline install from the staged files. The service stays disabled.
/opt/notoryx/gateway/staging/install-gateway.sh /opt/notoryx/gateway/staging /opt/notoryx/gateway
install -m 0644 /opt/notoryx/gateway/staging/gateway-requirements.txt /opt/notoryx/gateway/requirements.txt
rm -rf /opt/notoryx/gateway/staging
