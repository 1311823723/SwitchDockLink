#!/bin/bash
# Run only in the throwaway Debian guest, never on the host.
set -euo pipefail
cd /run/nsbt
ip route del default 2>/dev/null || :
for m in btusb btintel vhci_hcd bluetooth; do modprobe $m; echo "MODULE $m ready"; done
for f in *.deb; do
  name=${f%.deb}
  if ! dpkg-query -W -f='${db:Status-Status}' "$name" 2>/dev/null | grep -qx installed; then
      echo "Adding $name"
      dpkg-deb --fsys-tarfile "$f" | tar -x -C / --keep-directory-symlink --skip-old-files
  fi
done
ldconfig
mkdir -p /opt/nu
python3 -m zipfile -e nuxbt.whl /opt/nu
export PYTHONPATH=/opt/nu
python3 - <<'END_PY'
import nuxbt,dbus
import gi
from gi.repository import GLib
import os
print("NUXBT imported",nuxbt.__version__)
print("SDP exists",os.path.exists('/opt/nu/nuxbt/controller/sdp/switch-controller.xml'))
print("System bus", dbus.SystemBus().get_is_connected())
END_PY
command -v bluetoothd || ln -sf /usr/libexec/bluetooth/bluetoothd /usr/local/sbin/bluetoothd
command -v bluetoothctl
command -v hciconfig
command -v usbip
bluetoothd -v
usbip version
systemctl daemon-reload
systemctl stop bluetooth.service || true
dbus-send --system --type=method_call --print-reply --dest=org.freedesktop.DBus / org.freedesktop.DBus.ReloadConfig
mkdir -p /etc/systemd/system/bluetooth.service.d
# This controller uses classic Bluetooth HID only. Limit the disposable
# adapter to BR/EDR while pairing to avoid exposing unrelated LE services.
printf '[General]\nControllerMode=bredr\n' > /etc/bluetooth/main.conf
printf '[Service]\nExecStart=\nExecStart=/usr/libexec/bluetooth/bluetoothd --noplugin=input\n' >/etc/systemd/system/bluetooth.service.d/no-input.conf
systemctl daemon-reload
systemctl start bluetooth

echo SDL_GUEST_READY
