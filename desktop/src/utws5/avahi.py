"""DNS-SD über den Avahi-Daemon (D-Bus, Systembus): eigenen Dienst anmelden, andere finden.

Muss aus dem Thread mit der GLib-Hauptschleife benutzt werden; die Rückrufe kommen dort an.
"""
from __future__ import annotations

from typing import Callable

from gi.repository import Gio, GLib

from .sync import SERVICE_TYPE

BUS = "org.freedesktop.Avahi"
SERVER = "org.freedesktop.Avahi.Server"
GROUP = "org.freedesktop.Avahi.EntryGroup"
BROWSER = "org.freedesktop.Avahi.ServiceBrowser"
IF_UNSPEC = -1
PROTO_UNSPEC = -1
PROTO_INET = 0


class AvahiDiscovery:
    def __init__(self) -> None:
        self._bus: Gio.DBusConnection | None = None
        self._group: str | None = None
        self._browser: str | None = None
        self._subscriptions: list[int] = []
        self._on_found: Callable[[str, dict[str, str], str, int], None] | None = None
        self._on_lost: Callable[[str], None] | None = None
        self._own = ""

    def _call(self, path: str, interface: str, method: str, parameters: GLib.Variant | None, reply: str | None = None):
        return self._bus.call_sync(BUS, path, interface, method, parameters,
                                   GLib.VariantType(reply) if reply else None, Gio.DBusCallFlags.NONE, 3000, None)

    def start(self, instance: str, port: int, txt: dict[str, str], on_found, on_lost) -> bool:
        self.stop()
        self._on_found, self._on_lost, self._own = on_found, on_lost, instance
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            # Vor dem Anlegen des Browsers abonnieren: Avahi meldet bereits bekannte Dienste sofort.
            for signal, handler in (("ItemNew", self._item_new), ("ItemRemove", self._item_removed)):
                self._subscriptions.append(self._bus.signal_subscribe(
                    BUS, BROWSER, signal, None, None, Gio.DBusSignalFlags.NONE, handler))

            self._group = self._call("/", SERVER, "EntryGroupNew", None, "(o)").unpack()[0]
            records = [f"{key}={value}".encode("utf-8") for key, value in txt.items()]
            self._call(self._group, GROUP, "AddService", GLib.Variant(
                "(iiussssqaay)", (IF_UNSPEC, PROTO_UNSPEC, 0, instance, SERVICE_TYPE, "", "", port, records)))
            self._call(self._group, GROUP, "Commit", None)

            self._browser = self._call("/", SERVER, "ServiceBrowserNew", GLib.Variant(
                "(iissu)", (IF_UNSPEC, PROTO_UNSPEC, SERVICE_TYPE, "local", 0)), "(o)").unpack()[0]
            return True
        except GLib.Error:
            self.stop()
            return False

    def stop(self) -> None:
        bus = self._bus
        if bus is None:
            return
        for subscription in self._subscriptions:
            bus.signal_unsubscribe(subscription)
        self._subscriptions.clear()
        for path, interface in ((self._browser, BROWSER), (self._group, GROUP)):
            if path is not None:
                try:
                    self._call(path, interface, "Free", None)
                except GLib.Error:
                    pass
        self._browser = self._group = self._bus = None

    def _item_new(self, _bus, _sender, path, _interface, _signal, parameters) -> None:
        if path != self._browser or self._bus is None:
            return
        interface, protocol, name, kind, domain, _flags = parameters.unpack()
        if name == self._own:
            return
        self._resolve(interface, protocol, name, kind, domain, PROTO_INET)

    def _resolve(self, interface: int, protocol: int, name: str, kind: str, domain: str, address_protocol: int) -> None:
        def done(bus: Gio.DBusConnection, result) -> None:
            try:
                reply = bus.call_finish(result).unpack()
            except GLib.Error:
                # Kein IPv4 für diesen Dienst: jede Adresse nehmen.
                if address_protocol == PROTO_INET and self._bus is not None:
                    self._resolve(interface, protocol, name, kind, domain, PROTO_UNSPEC)
                return
            address, port, records = reply[7], reply[8], reply[9]
            if address.lower().startswith("fe80:"):
                address = f"{address}%{reply[0]}"  # verbindungslokal: nur mit Schnittstelle erreichbar
            txt: dict[str, str] = {}
            for record in records:
                key, _, value = bytes(record).decode("utf-8", "replace").partition("=")
                txt[key] = value
            if self._on_found is not None and self._bus is not None:
                self._on_found(name, txt, address, port)

        self._bus.call(BUS, "/", SERVER, "ResolveService",
                       GLib.Variant("(iisssiu)", (interface, protocol, name, kind, domain, address_protocol, 0)),
                       GLib.VariantType("(iissssisqaayu)"), Gio.DBusCallFlags.NONE, 5000, None, done)

    def _item_removed(self, _bus, _sender, path, _interface, _signal, parameters) -> None:
        if path != self._browser:
            return
        name = parameters.unpack()[2]
        if self._on_lost is not None:
            self._on_lost(name)
