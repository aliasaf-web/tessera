"""A friendly overview of how the desktop works, shown on first login and
whenever Super+/ is pressed."""

import os

from gi.repository import Gtk

from .layer import (button, click_outside_closes, fullscreen_overlay, hbox, label,
                    on_escape, set_monitor, vbox)
from .shortcuts import SECTIONS

TIPS = ("New windows open in the big space on the left; the others line up on the right. "
        "Drag a window's title bar onto another window to swap them, and drag the gap "
        "between the columns to make one side wider.")


def state_dir():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "tessera")


class Help:
    def __init__(self, shell):
        self.shell = shell
        self.window = fullscreen_overlay(shell.app, "tessera-help")
        backdrop = Gtk.Box()
        backdrop.add_css_class("backdrop")

        card = vbox(18)
        card.add_css_class("card")
        card.set_size_request(-1, -1)
        card.set_halign(Gtk.Align.CENTER)
        card.set_valign(Gtk.Align.CENTER)
        card.set_hexpand(True)
        card.set_vexpand(True)

        self.title = label("", "title")
        card.append(self.title)
        tips = label(TIPS, "dim", wrap=True)
        tips.set_max_width_chars(100)
        card.append(tips)

        # Two columns of about the same length, so everything fits on small
        # screens: Getting around and Workspaces, then Windows and More.
        columns = hbox(36)
        for group in (SECTIONS[0::2], SECTIONS[1::2]):
            grid = Gtk.Grid()
            grid.set_column_spacing(16)
            grid.set_row_spacing(7)
            grid.set_valign(Gtk.Align.START)
            row = 0
            for title, items in group:
                heading = label(title, "heading")
                heading.set_margin_top(8 if row else 0)
                grid.attach(heading, 0, row, 2, 1)
                row += 1
                for keys, what in items:
                    # Ways of doing the same thing, one under the other.
                    caps = vbox(4)
                    caps.set_valign(Gtk.Align.CENTER)
                    for way in keys.split(" / "):
                        cap = label(way.replace(" + ", "  +  "), "keycap")
                        cap.set_halign(Gtk.Align.START)
                        caps.append(cap)
                    grid.attach(caps, 0, row, 1, 1)
                    text = label(what, wrap=True)
                    text.set_max_width_chars(34)
                    grid.attach(text, 1, row, 1, 1)
                    row += 1
            columns.append(grid)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(560)
        scroller.set_child(columns)
        card.append(scroller)

        ok = button(text="Got it", css="flat danger", on_click=self.hide)
        ok.set_halign(Gtk.Align.END)
        card.append(ok)

        backdrop.append(card)
        self.window.set_child(backdrop)
        click_outside_closes(backdrop, card, self.hide)
        on_escape(self.window, self.hide)
        self.ok = ok

    def show(self, monitor=None):
        set_monitor(self.window, monitor)
        self.title.set_label("Welcome to Tessera" if self.first_run() else "Keyboard shortcuts")
        self.window.present()
        self.ok.grab_focus()

    def hide(self):
        self.window.set_visible(False)
        os.makedirs(state_dir(), exist_ok=True)
        open(os.path.join(state_dir(), "welcomed"), "w").close()

    def first_run(self):
        return not os.path.exists(os.path.join(state_dir(), "welcomed"))
