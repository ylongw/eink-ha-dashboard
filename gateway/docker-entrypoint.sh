#!/usr/bin/env bash
set -euo pipefail

if [[ "${ENABLE_BLE:-0}" == "1" || "${ENABLE_BLE:-0}" == "true" ]]; then
    mkdir -p /run/dbus
    rm -f /run/dbus/pid /run/dbus/system_bus_socket
    dbus-daemon --system --fork

    # Bring up host kernel hci0 adapter cleanly (if present)
    if command -v hciconfig >/dev/null 2>&1; then
        hciconfig "${BLE_ADAPTER:-hci0}" up 2>/dev/null || true
    fi

    # Start container-private BlueZ bluetoothd (zero modification to FnOS host OS)
    /usr/libexec/bluetooth/bluetoothd --experimental &
    sleep 1.5
    if command -v bluetoothctl >/dev/null 2>&1; then
        bluetoothctl power on >/dev/null 2>&1 || true
    fi
fi

exec python3 -m gateway.server \
    --host "${GATEWAY_HOST:-0.0.0.0}" \
    --port "${GATEWAY_PORT:-8780}" \
    ${GATEWAY_CONFIG:+--config "$GATEWAY_CONFIG"}
