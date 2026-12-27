"""Guest-only controller. No A/X, no arbitrary macros and no reconnect after loss."""

import select
import sys
import time
from pathlib import Path

import dbus
import nuxbt

KEYS = {
    "lr": ["L", "R"],
    "back": ["B"],
    "home": ["HOME"],
    "left": ["DPAD_LEFT"],
    "right": ["DPAD_RIGHT"],
    "up": ["DPAD_UP"],
    "down": ["DPAD_DOWN"],
}


def selected(hw):
    for _ in range(32):
        found = nuxbt.Nuxbt.get_available_adapters(None)
        if len(found) == 1:
            sysdev = Path("/sys/class/bluetooth", found[0].split("/")[-1]).resolve()
            for parent in sysdev.parents:
                if (parent / "idVendor").exists():
                    ids = ":".join(
                        (parent / field).read_text().strip() for field in ["idVendor", "idProduct"]
                    )
                    if hw == ids:
                        return found[0]
                    raise RuntimeError("Wrong USB adapter")
        time.sleep(0.5)
    raise RuntimeError("Missing USB radio")


def main(hw):
    path = selected(hw)
    bus = dbus.SystemBus(private=True)
    props = dbus.Interface(bus.get_object("org.bluez", path), "org.freedesktop.DBus.Properties")
    iface = "org.bluez.Adapter1"

    def switch(prop, value):
        if bool(props.Get(iface, prop)) != value:
            props.Set(iface, prop, dbus.Boolean(value), timeout=6)

    def hide():
        switch("Discoverable", False)
        switch("Pairable", False)

    def peers():
        objects = bus.get_object("org.bluez", "/").GetManagedObjects(
            dbus_interface="org.freedesktop.DBus.ObjectManager"
        )
        return [
            entry["org.bluez.Device1"] for entry in objects.values() if "org.bluez.Device1" in entry
        ]

    def console_connected():
        devices = [d for d in peers() if d.get("Connected")]
        return len(devices) == 1 and "nintendo" in str(devices[0].get("Alias", "")).lower()

    switch("Powered", True)
    hide()
    nx = nuxbt.Nuxbt()
    idx = None
    try:
        idx = nx.create_controller(nuxbt.PRO_CONTROLLER, adapter_path=path)
        print("SDL_PAIRING")
        paired = False
        announced = False
        observed = set()
        check_at = 0
        deadline = time.monotonic() + 70
        while time.monotonic() < deadline:
            state = nx.state[idx]["state"]
            if state == "crashed" or (paired and state != "connected"):
                raise ConnectionError("Disconnected")
            if not paired and time.monotonic() >= check_at:
                check_at = time.monotonic() + 0.4
                info = props.GetAll(iface)
                if (
                    not announced
                    and state == "connecting"
                    and info.get("Discoverable")
                    and info.get("Pairable")
                    and info.get("Alias") == "Pro Controller"
                    and int(info.get("Class", 0)) & 0x1FFF == 0x508
                ):
                    print("SDL_DISCOVERABLE")
                    announced = True
                # Only fixed status markers cross the serial link. No host addresses,
                # names, device lists, or persistent pairing data are exported.
                devices = peers()
                flags = {
                    "SDL_PEER": bool(devices),
                    "SDL_LINK": any(d.get("Connected") for d in devices),
                    "SDL_CONSOLE": any(
                        "nintendo" in str(d.get("Alias", "")).lower() for d in devices
                    ),
                }
                for name, present in flags.items():
                    if present and name not in observed:
                        observed.add(name)
                        print(name)
            if state == "connected" and not paired:
                hide()
                if not console_connected():
                    raise ConnectionError("Unconfirmed Nintendo device")
                print("SDL_PAIRED")
                paired = True
                deadline = time.monotonic() + 1200
            if not select.select([sys.stdin], [], [], 0.15)[0]:
                continue
            cmd = sys.stdin.readline().strip()
            if not cmd or cmd == "stop":
                break
            if not paired or cmd not in KEYS:
                raise ValueError("Unexpected command")
            nx.press_buttons(idx, KEYS[cmd], down=0.16, up=0.15, block=True)
            print("SDL_RELEASED_" + cmd)
        else:
            print("SDL_TIMEOUT" if paired else "SDL_PAIR_TIMEOUT")
    finally:
        hide()
        if idx is not None:
            nx.remove_controller(idx)
        bus.close()


if __name__ == "__main__":
    main(sys.argv[1])
