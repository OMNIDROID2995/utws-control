"""Gekoppelte Geräte und ihr Verbindungsstatus, über BlueZ am System-Bus."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from gi.repository import Gio, GLib

BLUEZ = "org.bluez"
DEVICE = "org.bluez.Device1"
ADAPTER = "org.bluez.Adapter1"


@dataclass(frozen=True)
class BtDevice:
    name: str
    address: str
    connected: bool
    path: str

    @property
    def looks_like_utws(self) -> bool:
        return "UTWS" in self.name.upper()


class Bluez:
    """Alle Methoden gehören in den GTK-Hauptthread."""

    def __init__(self, on_change: Callable[[], None] = lambda: None) -> None:
        self._on_change = on_change
        self._bus: Gio.DBusConnection | None = None
        self._objects: dict = {}
        self._subscriptions: list[int] = []
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            return
        for interface, member in (
            ("org.freedesktop.DBus.Properties", "PropertiesChanged"),
            ("org.freedesktop.DBus.ObjectManager", "InterfacesAdded"),
            ("org.freedesktop.DBus.ObjectManager", "InterfacesRemoved"),
        ):
            self._subscriptions.append(self._bus.signal_subscribe(
                BLUEZ, interface, member, None, None, Gio.DBusSignalFlags.NONE, self._on_signal))
        self._reload()

    def _on_signal(self, *_args) -> None:
        before = self._summary()
        self._reload()
        if self._summary() != before:
            self._on_change()

    def _summary(self):
        return (self.powered, tuple(self.devices()))

    def _reload(self) -> None:
        if self._bus is None:
            return
        try:
            reply = self._bus.call_sync(
                BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                None, GLib.VariantType("(a{oa{sa{sv}}})"), Gio.DBusCallFlags.NONE, 2000, None)
            self._objects = reply.unpack()[0]
        except GLib.Error:
            self._objects = {}  # BlueZ läuft nicht

    @property
    def available(self) -> bool:
        """Ob es überhaupt einen Bluetooth-Adapter gibt."""
        return any(ADAPTER in interfaces for interfaces in self._objects.values())

    @property
    def powered(self) -> bool:
        return any(interfaces.get(ADAPTER, {}).get("Powered") for interfaces in self._objects.values())

    def devices(self) -> list[BtDevice]:
        """Gekoppelte Geräte, UTWS-Geräte zuerst."""
        found = []
        for path, interfaces in self._objects.items():
            props = interfaces.get(DEVICE)
            if not props or not props.get("Paired"):
                continue
            address = props.get("Address", "")
            found.append(BtDevice(props.get("Alias") or props.get("Name") or address, address, bool(props.get("Connected")), path))
        return sorted(found, key=lambda d: (not d.looks_like_utws, d.name.lower()))

    def find(self, address: str | None) -> BtDevice | None:
        if not address:
            return None
        return next((d for d in self.devices() if d.address.upper() == address.upper()), None)

    def connect_device(self, address: str, done: Callable[[bool], None]) -> None:
        """Verbindet das Gerät mit diesem Rechner (Audio usw.), so wie der Schalter in den Einstellungen."""
        device = self.find(address)
        if self._bus is None or device is None:
            done(False)
            return

        def finished(bus, result) -> None:
            try:
                bus.call_finish(result)
                done(True)
            except GLib.Error:
                done(False)

        self._bus.call(BLUEZ, device.path, DEVICE, "Connect", None, None, Gio.DBusCallFlags.NONE, 25000, None, finished)
