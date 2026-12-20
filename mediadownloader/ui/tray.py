"""Native D-Bus StatusNotifierItem + DBusMenu system tray indicator for GTK 4.

Implements org.kde.StatusNotifierItem and com.canonical.dbusmenu directly over
Gio.DBus so it works natively in GTK 4 without GTK 3 / AppIndicator symbol
conflicts on Linux Mint Cinnamon (xapp-sn-watcher), KDE Plasma, GNOME
AppIndicator, XFCE, MATE, and Waybar.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib

from mediadownloader import APP_ID, APP_NAME

SNI_OBJECT_PATH = "/StatusNotifierItem"
MENU_OBJECT_PATH = "/MenuBar"
WATCHER_BUS_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_OBJECT_PATH = "/StatusNotifierWatcher"
WATCHER_INTERFACE = "org.kde.StatusNotifierWatcher"

SNI_INTROSPECTION_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <method name="ContextMenu">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Scroll">
      <arg name="delta" type="i" direction="in"/>
      <arg name="orientation" type="s" direction="in"/>
    </method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewAttentionIcon"/>
    <signal name="NewOverlayIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus">
      <arg name="status" type="s"/>
    </signal>
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="u" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="OverlayIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionMovieName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
  </interface>
</node>
"""

DBUSMENU_INTROSPECTION_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg name="updatedProps" type="a(ia{sv})"/>
      <arg name="removedProps" type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
    <signal name="ItemActivationRequested">
      <arg name="id" type="i"/>
      <arg name="timestamp" type="u"/>
    </signal>
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
  </interface>
</node>
"""

# Menu item IDs
ID_ROOT = 0
ID_TOGGLE_WINDOW = 1
ID_SEP_1 = 2
ID_PASTE = 3
ID_START_ALL = 4
ID_PAUSE_ALL = 5
ID_SEP_2 = 6
ID_CLIPBOARD = 7
ID_SPEED_LIMIT = 8
ID_SEP_3 = 9
ID_PREFERENCES = 10
ID_QUIT = 11


def _find_icon_theme_path() -> str:
    appdir = os.environ.get("APPDIR")
    if appdir:
        app_icons = Path(appdir) / "usr" / "share" / "icons" / "hicolor"
        if app_icons.exists():
            return str(app_icons)
    local_icons = Path(__file__).resolve().parent.parent.parent / "assets" / "icons" / "hicolor"
    if local_icons.exists():
        return str(local_icons)
    return ""


def _load_icon_pixmaps() -> list[tuple[int, int, bytes]]:
    """Load ARGB32 network-byte-order pixmaps for SNI IconPixmap fallback."""
    candidates: list[Path] = []
    appdir = os.environ.get("APPDIR")
    if appdir:
        candidates.append(
            Path(appdir) / "usr" / "share" / "icons" / "hicolor" / "32x32" / "apps" / f"{APP_ID}.png"
        )
    candidates.extend(
        [
            Path(__file__).resolve().parent.parent.parent
            / "assets"
            / "icons"
            / "hicolor"
            / "32x32"
            / "apps"
            / f"{APP_ID}.png",
            Path(f"/usr/share/icons/hicolor/32x32/apps/{APP_ID}.png"),
            Path(f"/usr/share/icons/hicolor/64x64/apps/{APP_ID}.png"),
        ]
    )
    icon_file = next((p for p in candidates if p.exists()), None)
    if not icon_file:
        return []
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(icon_file), 32, 32, True)
        if not pixbuf.get_has_alpha():
            pixbuf = pixbuf.add_alpha(False, 0, 0, 0)
        w = pixbuf.get_width()
        h = pixbuf.get_height()
        rowstride = pixbuf.get_rowstride()
        raw = pixbuf.get_pixels()
        out = bytearray(w * h * 4)
        dst = 0
        for y in range(h):
            row_start = y * rowstride
            for x in range(w):
                src = row_start + x * 4
                r = raw[src]
                g = raw[src + 1]
                b = raw[src + 2]
                a = raw[src + 3]
                out[dst] = a
                out[dst + 1] = r
                out[dst + 2] = g
                out[dst + 3] = b
                dst += 4
        return [(w, h, bytes(out))]
    except Exception:
        return []


class TrayIndicator:
    """Manages MediaDownloader's system tray icon and right-click menu over D-Bus."""

    def __init__(
        self,
        *,
        on_toggle_window: Callable[[], None],
        on_paste: Callable[[], None],
        on_start_all: Callable[[], None],
        on_pause_all: Callable[[], None],
        on_toggle_clipboard: Callable[[], None],
        on_toggle_speed_limit: Callable[[], None],
        on_preferences: Callable[[], None],
        on_quit: Callable[[], None],
        get_state: Callable[[], dict],
    ) -> None:
        self._on_toggle_window = on_toggle_window
        self._on_paste = on_paste
        self._on_start_all = on_start_all
        self._on_pause_all = on_pause_all
        self._on_toggle_clipboard = on_toggle_clipboard
        self._on_toggle_speed_limit = on_toggle_speed_limit
        self._on_preferences = on_preferences
        self._on_quit = on_quit
        self._get_state = get_state

        self._bus: Optional[Gio.DBusConnection] = None
        self._bus_name: str = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self._name_owner_id: int = 0
        self._watcher_id: int = 0
        self._sni_reg_id: int = 0
        self._menu_reg_id: int = 0
        self._revision: int = 1
        self._tooltip_body: str = "Ready to download"
        self._icon_theme_path: str = _find_icon_theme_path()
        self._icon_pixmaps: list[tuple[int, int, bytes]] = _load_icon_pixmaps()
        self._active: bool = False

    @property
    def is_active(self) -> bool:
        return self._active

    def start(self) -> bool:
        if self._active:
            return True
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except Exception:
            self._bus = None
            return False

        sni_info = Gio.DBusNodeInfo.new_for_xml(SNI_INTROSPECTION_XML)
        menu_info = Gio.DBusNodeInfo.new_for_xml(DBUSMENU_INTROSPECTION_XML)

        self._sni_reg_id = self._bus.register_object(
            SNI_OBJECT_PATH,
            sni_info.interfaces[0],
            self._on_sni_method_call,
            self._on_sni_get_property,
            None,
        )
        self._menu_reg_id = self._bus.register_object(
            MENU_OBJECT_PATH,
            menu_info.interfaces[0],
            self._on_menu_method_call,
            self._on_menu_get_property,
            None,
        )

        self._name_owner_id = Gio.bus_own_name_on_connection(
            self._bus,
            self._bus_name,
            Gio.BusNameOwnerFlags.NONE,
            self._on_name_acquired,
            None,
        )
        self._watcher_id = Gio.bus_watch_name_on_connection(
            self._bus,
            WATCHER_BUS_NAME,
            Gio.BusNameWatcherFlags.NONE,
            self._on_watcher_appeared,
            None,
        )
        self._active = True
        return True

    def stop(self) -> None:
        if not self._active:
            return
        self._active = False
        if self._watcher_id:
            Gio.bus_unwatch_name(self._watcher_id)
            self._watcher_id = 0
        if self._name_owner_id:
            Gio.bus_unown_name(self._name_owner_id)
            self._name_owner_id = 0
        if self._bus is not None:
            if self._sni_reg_id:
                self._bus.unregister_object(self._sni_reg_id)
                self._sni_reg_id = 0
            if self._menu_reg_id:
                self._bus.unregister_object(self._menu_reg_id)
                self._menu_reg_id = 0

    def _on_name_acquired(self, _conn: Gio.DBusConnection, _name: str) -> None:
        self._register_with_watcher()

    def _on_watcher_appeared(self, _conn: Gio.DBusConnection, _name: str, _owner: str) -> None:
        self._register_with_watcher()

    def _register_with_watcher(self) -> None:
        if not self._bus or not self._active:
            return
        self._bus.call(
            WATCHER_BUS_NAME,
            WATCHER_OBJECT_PATH,
            WATCHER_INTERFACE,
            "RegisterStatusNotifierItem",
            GLib.Variant("(s)", (self._bus_name,)),
            None,
            Gio.DBusCallFlags.NONE,
            2000,
            None,
            None,
        )

    def update(self, *, tooltip_body: Optional[str] = None, refresh_menu: bool = True) -> None:
        if not self._active or not self._bus:
            return
        if tooltip_body is not None and tooltip_body != self._tooltip_body:
            self._tooltip_body = tooltip_body
            try:
                self._bus.emit_signal(
                    None,
                    SNI_OBJECT_PATH,
                    "org.kde.StatusNotifierItem",
                    "NewToolTip",
                    None,
                )
            except Exception:
                pass
        if refresh_menu:
            self._revision += 1
            try:
                self._bus.emit_signal(
                    None,
                    MENU_OBJECT_PATH,
                    "com.canonical.dbusmenu",
                    "LayoutUpdated",
                    GLib.Variant("(ui)", (self._revision, ID_ROOT)),
                )
            except Exception:
                pass

    # ── StatusNotifierItem handlers ──────────────────────────────────────

    def _on_sni_method_call(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        method: str,
        _params: GLib.Variant,
        invocation: Gio.DBusMethodInvocation,
    ) -> None:
        if method == "Activate":
            GLib.idle_add(self._call_and_false, self._on_toggle_window)
        elif method == "SecondaryActivate":
            GLib.idle_add(self._call_and_false, self._on_paste)
        invocation.return_value(None)

    def _on_sni_get_property(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        prop: str,
    ) -> Optional[GLib.Variant]:
        if prop == "Category":
            return GLib.Variant("s", "ApplicationStatus")
        if prop == "Id":
            return GLib.Variant("s", "mediadownloader")
        if prop == "Title":
            return GLib.Variant("s", APP_NAME)
        if prop == "Status":
            return GLib.Variant("s", "Active")
        if prop == "WindowId":
            return GLib.Variant("u", 0)
        if prop == "IconThemePath":
            return GLib.Variant("s", self._icon_theme_path)
        if prop == "IconName":
            return GLib.Variant("s", APP_ID)
        if prop == "IconPixmap":
            return GLib.Variant("a(iiay)", self._icon_pixmaps)
        if prop in ("OverlayIconName", "AttentionIconName", "AttentionMovieName"):
            return GLib.Variant("s", "")
        if prop in ("OverlayIconPixmap", "AttentionIconPixmap"):
            return GLib.Variant("a(iiay)", [])
        if prop == "ToolTip":
            return GLib.Variant("(sa(iiay)ss)", (APP_ID, [], APP_NAME, self._tooltip_body))
        if prop == "ItemIsMenu":
            return GLib.Variant("b", False)
        if prop == "Menu":
            return GLib.Variant("o", MENU_OBJECT_PATH)
        return None

    # ── DBusMenu handlers ────────────────────────────────────────────────

    def _build_menu_items(self) -> list[tuple[int, dict[str, GLib.Variant]]]:
        st = self._get_state()
        visible = bool(st.get("window_visible", True))
        clip = bool(st.get("clipboard_monitor", False))
        limit = bool(st.get("speed_limit_enabled", False))
        limit_kbps = int(st.get("speed_limit_kbps", 1024))
        has_active = bool(st.get("has_active", False))
        has_pending = bool(st.get("has_pending", False))

        return [
            (
                ID_TOGGLE_WINDOW,
                {
                    "label": GLib.Variant("s", "Hide MediaDownloader" if visible else "Show MediaDownloader"),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_SEP_1,
                {
                    "type": GLib.Variant("s", "separator"),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_PASTE,
                {
                    "label": GLib.Variant("s", "Paste Link from Clipboard"),
                    "icon-name": GLib.Variant("s", "edit-paste-symbolic"),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_START_ALL,
                {
                    "label": GLib.Variant("s", "Start All Downloads"),
                    "icon-name": GLib.Variant("s", "media-playback-start-symbolic"),
                    "enabled": GLib.Variant("b", has_pending),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_PAUSE_ALL,
                {
                    "label": GLib.Variant("s", "Pause All Downloads"),
                    "icon-name": GLib.Variant("s", "media-playback-pause-symbolic"),
                    "enabled": GLib.Variant("b", has_active),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_SEP_2,
                {
                    "type": GLib.Variant("s", "separator"),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_CLIPBOARD,
                {
                    "label": GLib.Variant("s", "Clipboard Monitor"),
                    "toggle-type": GLib.Variant("s", "checkmark"),
                    "toggle-state": GLib.Variant("i", 1 if clip else 0),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_SPEED_LIMIT,
                {
                    "label": GLib.Variant("s", f"Speed Limit ({limit_kbps} KB/s)"),
                    "toggle-type": GLib.Variant("s", "checkmark"),
                    "toggle-state": GLib.Variant("i", 1 if limit else 0),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_SEP_3,
                {
                    "type": GLib.Variant("s", "separator"),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_PREFERENCES,
                {
                    "label": GLib.Variant("s", "Preferences"),
                    "icon-name": GLib.Variant("s", "preferences-system-symbolic"),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
            (
                ID_QUIT,
                {
                    "label": GLib.Variant("s", "Quit MediaDownloader"),
                    "icon-name": GLib.Variant("s", "application-exit-symbolic"),
                    "enabled": GLib.Variant("b", True),
                    "visible": GLib.Variant("b", True),
                },
            ),
        ]

    @staticmethod
    def _filter_props(props: dict[str, GLib.Variant], requested: list[str]) -> dict[str, GLib.Variant]:
        if not requested:
            return props
        return {k: v for k, v in props.items() if k in requested}

    def _on_menu_get_property(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        prop: str,
    ) -> Optional[GLib.Variant]:
        if prop == "Version":
            return GLib.Variant("u", 3)
        if prop == "TextDirection":
            return GLib.Variant("s", "ltr")
        if prop == "Status":
            return GLib.Variant("s", "normal")
        if prop == "IconThemePath":
            return GLib.Variant("as", [self._icon_theme_path] if self._icon_theme_path else [])
        return None

    def _on_menu_method_call(
        self,
        _conn: Gio.DBusConnection,
        _sender: str,
        _path: str,
        _iface: str,
        method: str,
        params: GLib.Variant,
        invocation: Gio.DBusMethodInvocation,
    ) -> None:
        if method == "GetLayout":
            parent_id, depth, prop_names = params.unpack()
            items = self._build_menu_items()
            if parent_id == ID_ROOT:
                children = (
                    [
                        GLib.Variant("(ia{sv}av)", (item_id, self._filter_props(props, prop_names), []))
                        for item_id, props in items
                    ]
                    if depth != 0
                    else []
                )
                root_props = {"children-display": GLib.Variant("s", "submenu")}
                layout = (ID_ROOT, self._filter_props(root_props, prop_names), children)
            else:
                item_map = dict(items)
                props = self._filter_props(item_map.get(parent_id, {}), prop_names)
                layout = (parent_id, props, [])
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self._revision, layout)))
            return

        if method == "GetGroupProperties":
            ids, prop_names = params.unpack()
            item_map = dict(self._build_menu_items())
            result = []
            for item_id in ids:
                if item_id == ID_ROOT:
                    props = {"children-display": GLib.Variant("s", "submenu")}
                    result.append((ID_ROOT, self._filter_props(props, prop_names)))
                elif item_id in item_map:
                    result.append((item_id, self._filter_props(item_map[item_id], prop_names)))
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (result,)))
            return

        if method == "GetProperty":
            item_id, name = params.unpack()
            item_map = dict(self._build_menu_items())
            val = item_map.get(item_id, {}).get(name, GLib.Variant("s", ""))
            invocation.return_value(GLib.Variant("(v)", (val,)))
            return

        if method == "Event":
            item_id, event_id, _data, _ts = params.unpack()
            if event_id == "clicked":
                self._dispatch_menu_click(item_id)
            invocation.return_value(None)
            return

        if method == "EventGroup":
            events = params.unpack()[0]
            for item_id, event_id, _data, _ts in events:
                if event_id == "clicked":
                    self._dispatch_menu_click(item_id)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
            return

        if method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (True,)))
            return

        if method == "AboutToShowGroup":
            ids = params.unpack()[0]
            invocation.return_value(GLib.Variant("(aiai)", (list(ids), [])))
            return

        invocation.return_value(None)

    def _dispatch_menu_click(self, item_id: int) -> None:
        handlers = {
            ID_TOGGLE_WINDOW: self._on_toggle_window,
            ID_PASTE: self._on_paste,
            ID_START_ALL: self._on_start_all,
            ID_PAUSE_ALL: self._on_pause_all,
            ID_CLIPBOARD: self._on_toggle_clipboard,
            ID_SPEED_LIMIT: self._on_toggle_speed_limit,
            ID_PREFERENCES: self._on_preferences,
            ID_QUIT: self._on_quit,
        }
        cb = handlers.get(item_id)
        if cb:
            GLib.idle_add(self._call_and_false, cb)

    @staticmethod
    def _call_and_false(fn: Callable[[], None]) -> bool:
        fn()
        return False
