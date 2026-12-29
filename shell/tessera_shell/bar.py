"""The bar along the bottom of the screen."""

import time

from gi.repository import GLib, Gtk

from . import clock, ipc
from .layer import Edge, Layer, button, clear, hbox, icon, label, layer_window


class Bar:
    def __init__(self, shell, monitor):
        self.shell = shell
        self.monitor = monitor
        size = shell.metrics(monitor)
        self.window = layer_window(
            shell.app, "tessera-bar", Layer.TOP,
            (Edge.BOTTOM, Edge.LEFT, Edge.RIGHT),
            {Edge.BOTTOM: size["margin"], Edge.LEFT: size["gaps"], Edge.RIGHT: size["gaps"]},
            monitor=monitor, exclusive=True)
        self.window.set_default_size(-1, size["bar"])

        center = Gtk.CenterBox()
        center.add_css_class("bar")
        if size["compact"]:
            center.add_css_class("compact")

        apps = button(icon("view-app-grid-symbolic", 18), css="round",
                      tooltip="All apps  (Super)",
                      on_click=lambda: shell.toggle_launcher(self.monitor))
        self.ws_box = hbox(0)
        self._ws_key = None  # what the dots last showed
        self.ws_box.add_css_class("pill")
        self.ws_box.add_css_class("workspaces")
        self.ws_box.set_valign(Gtk.Align.FILL)
        self._scroll_total = 0.0
        self._scroll_ready = True
        scroll = Gtk.EventControllerScroll.new(
            Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self._on_scroll)
        self.ws_box.add_controller(scroll)
        left = hbox(10 if not size["compact"] else 8, apps, self.ws_box)
        center.set_start_widget(left)

        self.net_icon = icon("network-wireless-offline-symbolic")
        self.vol_icon = icon("audio-volume-high-symbolic")
        self.bat_icon = icon("battery-good-symbolic")
        self.bat_label = label("", "percent")
        self.clock = label("", "clock")
        self.bt_icon = icon("bluetooth-active-symbolic")
        self.notif_icon = icon("notifications-disabled-symbolic")
        status_box = hbox(12, self.notif_icon, self.net_icon, self.bt_icon, self.vol_icon,
                          hbox(4, self.bat_icon, self.bat_label), self.clock)
        self.status = button(status_box, css="status", tooltip="Quick settings",
                             on_click=lambda: shell.toggle_quick_settings(self.monitor))
        center.set_end_widget(self.status)

        self.window.set_child(center)
        self.window.present()

        self._listeners = [
            (shell.network, self.update_network),
            (shell.audio, self.update_audio),
            (shell.battery, self.update_battery),
            (shell.bluetooth, self.update_bluetooth),
        ]
        for service, callback in self._listeners:
            service.connect(callback)
        shell.notifications.connect_history(self.update_notifications)
        self.update_clock()
        self._clock_source = GLib.timeout_add_seconds(self._seconds_to_minute(), self._tick)
        self.update_workspaces(shell.state)

    def destroy(self):
        if self._clock_source:
            GLib.source_remove(self._clock_source)
            self._clock_source = None
        for service, callback in self._listeners:
            service.disconnect(callback)
        self.shell.notifications.disconnect_history(self.update_notifications)
        self.window.destroy()

    @staticmethod
    def _seconds_to_minute():
        return max(1, 60 - time.localtime().tm_sec)

    def _tick(self):
        self.update_clock()
        self._clock_source = GLib.timeout_add_seconds(self._seconds_to_minute(), self._tick)
        return False

    def _on_scroll(self, _ctrl, dx, dy):
        """Scrolling over the dots moves between workspaces."""
        if not self._scroll_ready:
            return True
        self._scroll_total += dy if abs(dy) >= abs(dx) else dx
        if abs(self._scroll_total) >= 1.0:
            self._send_workspace("next" if self._scroll_total > 0 else "prev")
            self._scroll_total = 0.0
            self._scroll_ready = False
            GLib.timeout_add(250, self._scroll_cooldown)
        return True

    def _scroll_cooldown(self):
        self._scroll_ready = True
        self._scroll_total = 0.0
        return False

    def update_clock(self):
        # clock.py rather than time.strftime: the desktop follows the language for
        # names and dates everywhere else, and the day without its leading zero is
        # spelled in a way only one C library understands.
        text = clock.clock_text()
        if text:
            self.clock.set_label(text)
        self.status.set_tooltip_text(clock.date_text(with_year=True))

    def update_network(self):
        net = self.shell.network
        self.net_icon.set_from_icon_name(net.icon())
        self.net_icon.set_visible(net.available)
        self.net_icon.set_tooltip_text(net.describe())

    def update_audio(self):
        audio = self.shell.audio
        self.vol_icon.set_from_icon_name(audio.icon())
        self.vol_icon.set_visible(audio.available)
        self.vol_icon.set_tooltip_text(audio.describe())

    def update_battery(self):
        bat = self.shell.battery
        self.bat_icon.get_parent().set_visible(bat.present)
        if bat.present:
            self.bat_icon.set_from_icon_name(bat.icon_name)
            self.bat_label.set_label(f"{bat.percent}%")
            text = bat.describe()
            self.bat_icon.get_parent().set_tooltip_text(
                text if text.startswith("Battery") else f"Battery {text}")

    def update_bluetooth(self):
        bt = self.shell.bluetooth
        names = bt.connected_names()
        self.bt_icon.set_visible(bool(bt.available and bt.powered and names))
        self.bt_icon.set_tooltip_text("Bluetooth: " + ", ".join(names))

    def update_notifications(self):
        n = self.shell.notifications
        count = n.unseen_count
        new = f"{count} new notification" if count == 1 else f"{count} new notifications"
        if n.dnd:
            self.notif_icon.set_from_icon_name("notifications-disabled-symbolic")
            self.notif_icon.set_tooltip_text(
                f"Do not disturb is on, {new}" if count else "Do not disturb is on")
            self.notif_icon.set_visible(True)
        elif count:
            self.notif_icon.set_from_icon_name("preferences-system-notifications-symbolic")
            self.notif_icon.set_tooltip_text(new)
            self.notif_icon.set_visible(True)
        else:
            self.notif_icon.set_visible(False)

    def set_open(self, is_open):
        if is_open:
            self.status.add_css_class("open")
        else:
            self.status.remove_css_class("open")

    def _send_workspace(self, which):
        """Changes the workspace of this bar's own screen."""
        screen = self.monitor.get_connector()
        if screen:
            ipc.send_async("workspace", which, screen)
        else:
            ipc.send_async("workspace", which)

    def _own_screen(self, state):
        """This screen's part of the state; the screen in use's if this one
        isn't listed."""
        screen = self.monitor.get_connector()
        for own in state.get("outputs", []):
            if own.get("name") == screen:
                return own
        return state

    def update_workspaces(self, state):
        own = self._own_screen(state)
        current = own.get("workspace", 1)
        occupied = set(own.get("occupied", []))
        urgent = set(own.get("urgent", []))
        # Most state messages (a window title changed, and so on) leave the
        # dots as they are.
        key = (current, frozenset(occupied), frozenset(urgent))
        if key == self._ws_key:
            return
        self._ws_key = key
        clear(self.ws_box)
        count = max([3, current] + list(occupied))
        for i in range(1, count + 1):
            dot = Gtk.Button()
            dot.add_css_class("ws-dot")
            tooltip = f"Workspace {i}  (Super+{i})"
            if i == current:
                dot.add_css_class("current")
            elif i in urgent:
                dot.add_css_class("urgent")
                tooltip = f"Workspace {i}: a window there needs you  (Super+{i})"
            elif i in occupied:
                dot.add_css_class("occupied")
            dot.set_valign(Gtk.Align.CENTER)
            dot.set_halign(Gtk.Align.CENTER)
            dot.set_focus_on_click(False)
            dot.set_can_target(False)
            hit = Gtk.Button()
            hit.add_css_class("ws-hit")
            hit.set_child(dot)
            hit.set_tooltip_text(tooltip)
            hit.set_focus_on_click(False)
            hit.connect("clicked", lambda _b, n=i: self._send_workspace(n))
            self.ws_box.append(hit)
