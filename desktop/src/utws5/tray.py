"""Symbol im Benachrichtigungsbereich über das StatusNotifierItem-Protokoll (KDE/AppIndicator).

GNOME zeigt es mit der Erweiterung „AppIndicator and KStatusNotifierItem Support“, KDE Plasma und
die meisten anderen Desktops von sich aus. Das Menü läuft über `com.canonical.dbusmenu`. Beides
wird direkt über D-Bus gesprochen, ohne zusätzliche Bibliothek. Gibt es keinen Tray, passiert
einfach nichts.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from gi.repository import Gio, GLib

WATCHER = "org.kde.StatusNotifierWatcher"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/StatusNotifierItem/Menu"

_ITEM_XML = """
<node><interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="WindowId" type="u" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="IconThemePath" type="s" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewTitle"/>
  <signal name="NewIcon"/>
  <signal name="NewToolTip"/>
  <signal name="NewStatus"><arg type="s"/></signal>
</interface></node>
"""

_MENU_XML = """
<node><interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/>
  <property name="TextDirection" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout">
    <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
    <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
  </method>
  <method name="GetGroupProperties">
    <arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/>
  </method>
  <method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
  <method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
  <method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/></method>
  <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
  <signal name="ItemActivationRequested"><arg type="i"/><arg type="u"/></signal>
</interface></node>
"""


@dataclass
class MenuItem:
    """Ein Eintrag im Tray-Menü. `checked` None = normaler Eintrag, sonst ein Häkchen-Eintrag."""

    label: str = ""
    action: Callable[[], None] | None = None
    enabled: bool = True
    checked: bool | None = None
    separator: bool = False

    def properties(self) -> dict:
        if self.separator:
            return {"type": GLib.Variant("s", "separator")}
        props = {
            # Unterstriche wären sonst Tastenkürzel-Markierungen.
            "label": GLib.Variant("s", self.label.replace("_", "__")),
            "enabled": GLib.Variant("b", self.enabled and self.action is not None),
        }
        if self.checked is not None:
            props["toggle-type"] = GLib.Variant("s", "checkmark")
            props["toggle-state"] = GLib.Variant("i", 1 if self.checked else 0)
        return props


class Tray:
    def __init__(
        self,
        connection: Gio.DBusConnection,
        item_id: str,
        title: str,
        icon_name: str,
        icon_theme_path: str = "",
        on_activate: Callable[[], None] = lambda: None,
    ) -> None:
        self._connection = connection
        self._id = item_id
        self._title = title
        self._icon_name = icon_name
        self._icon_theme_path = icon_theme_path
        self._on_activate = on_activate
        self._items: list[MenuItem] = []
        self._revision = 1
        self._registrations: list[int] = []
        self._watch = 0
        # Ob gerade ein Tray-Host da ist, der das Symbol anzeigt.
        self.visible = False
        self.on_visibility_changed: Callable[[], None] = lambda: None

    # ------------------------------------------------------------------- Lebenszyklus

    def start(self) -> None:
        if self._registrations:
            return
        item = Gio.DBusNodeInfo.new_for_xml(_ITEM_XML).interfaces[0]
        menu = Gio.DBusNodeInfo.new_for_xml(_MENU_XML).interfaces[0]
        try:
            self._registrations.append(self._connection.register_object(ITEM_PATH, item, self._item_call, self._item_get, None))
            self._registrations.append(self._connection.register_object(MENU_PATH, menu, self._menu_call, self._menu_get, None))
        except GLib.Error:
            self.stop()
            return
        self._watch = Gio.bus_watch_name_on_connection(
            self._connection, WATCHER, Gio.BusNameWatcherFlags.NONE, self._watcher_appeared, self._watcher_vanished)

    def stop(self) -> None:
        if self._watch:
            Gio.bus_unwatch_name(self._watch)
            self._watch = 0
        for registration in self._registrations:
            self._connection.unregister_object(registration)
        self._registrations.clear()
        self._set_visible(False)

    def _watcher_appeared(self, connection, name, owner) -> None:
        def registered(bus, result) -> None:
            try:
                bus.call_finish(result)
                self._set_visible(True)
            except GLib.Error:
                self._set_visible(False)

        # Als Dienst gilt die eigene Bus-Adresse; der Pfad sagt dem Host, wo das Objekt liegt.
        connection.call(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                        GLib.Variant("(s)", (ITEM_PATH,)), None, Gio.DBusCallFlags.NONE, 3000, None, registered)

    def _watcher_vanished(self, connection, name) -> None:
        self._set_visible(False)

    def _set_visible(self, visible: bool) -> None:
        if visible != self.visible:
            self.visible = visible
            self.on_visibility_changed()

    # ------------------------------------------------------------------------- Inhalt

    def set_title(self, title: str) -> None:
        if title == self._title:
            return
        self._title = title
        self._emit(ITEM_PATH, "org.kde.StatusNotifierItem", "NewTitle", None)
        self._emit(ITEM_PATH, "org.kde.StatusNotifierItem", "NewToolTip", None)

    def set_menu(self, items: list[MenuItem]) -> None:
        if [(i.label, i.enabled, i.checked, i.separator) for i in items] == [(i.label, i.enabled, i.checked, i.separator) for i in self._items]:
            self._items = items  # nur die Aktionen austauschen
            return
        self._items = items
        self._revision += 1
        self._emit(MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated", GLib.Variant("(ui)", (self._revision, 0)))

    def _emit(self, path: str, interface: str, signal: str, parameters: GLib.Variant | None) -> None:
        if not self._registrations:
            return
        try:
            self._connection.emit_signal(None, path, interface, signal, parameters)
        except GLib.Error:
            pass

    # ------------------------------------------------------------- StatusNotifierItem

    def _item_get(self, connection, sender, path, interface, name):
        values = {
            "Category": GLib.Variant("s", "Hardware"),
            "Id": GLib.Variant("s", self._id),
            "Title": GLib.Variant("s", self._title),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("u", 0),
            "IconName": GLib.Variant("s", self._icon_name),
            "IconThemePath": GLib.Variant("s", self._icon_theme_path),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", (self._icon_name, [], self._title, "")),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", MENU_PATH),
        }
        return values.get(name)

    def _item_call(self, connection, sender, path, interface, method, parameters, invocation) -> None:
        if method in ("Activate", "SecondaryActivate"):
            self._on_activate()
        invocation.return_value(None)

    # ----------------------------------------------------------------------- dbusmenu

    def _layout(self) -> GLib.Variant:
        children = [GLib.Variant("(ia{sv}av)", (index + 1, item.properties(), [])) for index, item in enumerate(self._items)]
        return GLib.Variant("(u(ia{sv}av))", (self._revision, (0, {"children-display": GLib.Variant("s", "submenu")}, children)))

    def _menu_get(self, connection, sender, path, interface, name):
        values = {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", []),
        }
        return values.get(name)

    def _activate(self, item_id: int) -> bool:
        if not 1 <= item_id <= len(self._items):
            return False
        item = self._items[item_id - 1]
        if item.action is not None and item.enabled and not item.separator:
            # Erst nach der D-Bus-Antwort ausführen; die Aktion darf das Menü neu aufbauen.
            GLib.idle_add(lambda: item.action() and False)
        return True

    def _menu_call(self, connection, sender, path, interface, method, parameters, invocation) -> None:
        args = parameters.unpack()
        if method == "GetLayout":
            invocation.return_value(self._layout())
        elif method == "GetGroupProperties":
            wanted = args[0]
            rows = [(index + 1, item.properties()) for index, item in enumerate(self._items) if not wanted or index + 1 in wanted]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (rows,)))
        elif method == "GetProperty":
            item_id, name = args
            props = self._items[item_id - 1].properties() if 1 <= item_id <= len(self._items) else {}
            invocation.return_value(GLib.Variant("(v)", (props.get(name, GLib.Variant("s", "")),)))
        elif method == "Event":
            if args[1] == "clicked":
                self._activate(args[0])
            invocation.return_value(None)
        elif method == "EventGroup":
            errors = [event[0] for event in args[0] if event[1] == "clicked" and not self._activate(event[0])]
            invocation.return_value(GLib.Variant("(ai)", (errors,)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
