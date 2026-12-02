#!/usr/bin/env python3
"""
Screen Color Modes
==================
Choose the GNOME color mode (default / sdr-native / bt2100) for each connected
screen. Only the color mode is changed. Resolution, refresh rate, VRR, scale,
position, rotation, primary screen and mirroring are passed back exactly as
GNOME reports them.

Usage
-----
  python3 color-mode-switcher.py                    open the window
  python3 color-mode-switcher.py --apply-saved      no window: re-apply your saved choices
  python3 color-mode-switcher.py --reset-default    no window: every screen back to "default"
  python3 color-mode-switcher.py --install-launcher add it to the app menu

Needs: GNOME (Mutter) on Wayland, python3-gobject and GTK 4 (window only).
The color modes themselves need GNOME 48+ (bt2100) or GNOME 50+ (sdr-native).
"""

import json
import os
import shutil
import subprocess
import sys

import gi
from gi.repository import Gio, GLib

APP_ID = "local.ColorModeSwitcher"
BUS = "org.gnome.Mutter.DisplayConfig"
PATH = "/org/gnome/Mutter/DisplayConfig"
IFACE = "org.gnome.Mutter.DisplayConfig"

# Numeric codes of Mutter's D-Bus API. If a screen that you know is in
# sdr-native shows another name in the window, these numbers are wrong for your
# Mutter version: do not press Apply, and fix them here.
MODE_NAMES = {0: "default", 1: "bt2100", 2: "sdr-native"}
MODE_NUMS = {name: num for num, name in MODE_NAMES.items()}
MODE_LABELS = {
    "default": "Default",
    "sdr-native": "Wide gamut, sRGB shown correctly (sdr-native)",
    "bt2100": "HDR (bt2100)",
}

SETTINGS_FILE = os.path.join(GLib.get_user_config_dir(), "color-mode-switcher", "choices.json")


# --------------------------------------------------------------------------
# Talking to GNOME
# --------------------------------------------------------------------------

def _bus():
    return Gio.bus_get_sync(Gio.BusType.SESSION, None)


def get_state():
    """Raw reply of GetCurrentState: (serial, monitors, logical_monitors, properties)."""
    reply = _bus().call_sync(BUS, PATH, IFACE, "GetCurrentState", None, None,
                             Gio.DBusCallFlags.NONE, -1, None)
    return reply.unpack()


def parse_state(raw):
    """Turn the raw reply into a simple list of screens (plain Python)."""
    _serial, monitors, logicals, _props = raw
    enabled = {spec[0] for lm in logicals for spec in lm[5]}
    screens = []
    for spec, modes, mprops in monitors:
        connector, vendor, product, serial_no = spec
        supported = list(mprops.get("supported-color-modes", []))
        if 0 not in supported:
            supported.insert(0, 0)
        screens.append({
            "connector": connector,
            "name": mprops.get("display-name") or f"{vendor} {product}".strip(),
            "key": f"{vendor}|{product}|{serial_no}",
            "builtin": bool(mprops.get("is-builtin", False)),
            "enabled": connector in enabled,
            "current": int(mprops.get("color-mode", 0)),
            "supported": supported,
        })
    return screens


def build_request(raw, wanted):
    """
    Rebuild the current layout 1:1 and change only the color mode of the screens
    listed in `wanted` ({connector: color_mode_number}). Plain Python result:
    (serial, logical_monitors, global_properties); values that need a D-Bus type
    are (type, value) pairs.
    """
    serial, monitors, logicals, props = raw
    info = {m[0][0]: m for m in monitors}
    out = []
    for x, y, scale, transform, primary, specs, _lprops in logicals:
        members = []
        for spec in specs:
            connector = spec[0]
            _spec, modes, mprops = info[connector]
            mode_id = next((m[0] for m in modes if m[6].get("is-current")), None) \
                or next((m[0] for m in modes if m[6].get("is-preferred")), None)
            if mode_id is None:
                raise RuntimeError(f"No current mode found for {connector}")
            p = {}
            if mprops.get("is-underscanning"):
                p["enable_underscanning"] = ("b", True)
            if "supported-color-modes" in mprops:
                p["color-mode"] = ("u", int(wanted.get(connector, mprops.get("color-mode", 0))))
            if isinstance(mprops.get("rgb-range"), int):
                p["rgb-range"] = ("u", mprops["rgb-range"])
            members.append((connector, mode_id, p))
        out.append((x, y, scale, transform, primary, members))
    gprops = {}
    if isinstance(props.get("layout-mode"), int):
        gprops["layout-mode"] = ("u", props["layout-mode"])
    return serial, out, gprops


def _to_variant(request, method):
    serial, logicals, gprops = request
    lms = [(x, y, s, t, p,
            [(c, m, {k: GLib.Variant(*kv) for k, kv in pr.items()}) for c, m, pr in members])
           for x, y, s, t, p, members in logicals]
    return GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})",
                        (serial, method, lms, {k: GLib.Variant(*kv) for k, kv in gprops.items()}))


def apply_config(raw, wanted, persistent=True):
    """Check the new configuration first (method 0), then apply it (1 = this session, 2 = saved)."""
    request = build_request(raw, wanted)
    bus = _bus()
    for method in (0, 2 if persistent else 1):
        bus.call_sync(BUS, PATH, IFACE, "ApplyMonitorsConfig", _to_variant(request, method),
                      None, Gio.DBusCallFlags.NONE, -1, None)


# --------------------------------------------------------------------------
# Saved choices (stored by name, so they survive Mutter version changes)
# --------------------------------------------------------------------------

def load_saved():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def store_saved(data):
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def wanted_from_saved(screens, saved):
    wanted = {}
    for s in screens:
        num = MODE_NUMS.get(saved.get(s["key"]))
        if s["enabled"] and num is not None and num in s["supported"] and num != s["current"]:
            wanted[s["connector"]] = num
    return wanted


def wanted_all_default(screens):
    return {s["connector"]: 0 for s in screens if s["enabled"] and s["current"] != 0}


# --------------------------------------------------------------------------
# Launcher (app menu entry)
# --------------------------------------------------------------------------

def install_launcher():
    data_dir = os.path.join(GLib.get_user_data_dir(), "color-mode-switcher")
    os.makedirs(data_dir, exist_ok=True)
    script = os.path.join(data_dir, "color-mode-switcher.py")
    if os.path.abspath(__file__) != script:
        shutil.copy2(os.path.abspath(__file__), script)
    py = sys.executable or "python3"
    base = f'"{py}" "{script}"'
    entry = f"""[Desktop Entry]
Type=Application
Name=Screen Color Modes
Comment=Choose the color mode for each screen
Exec={base}
Icon=preferences-desktop-display
Terminal=false
Categories=Settings;GTK;
Actions=restore;reset;

[Desktop Action restore]
Name=Restore saved color modes
Exec={base} --apply-saved

[Desktop Action reset]
Name=Reset all screens to default
Exec={base} --reset-default
"""
    apps = os.path.join(GLib.get_user_data_dir(), "applications")
    os.makedirs(apps, exist_ok=True)
    path = os.path.join(apps, APP_ID + ".desktop")
    with open(path, "w", encoding="utf-8") as f:
        f.write(entry)
    os.chmod(path, 0o755)
    return path


# --------------------------------------------------------------------------
# Window
# --------------------------------------------------------------------------

def run_gui():
    try:
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk
    except (ValueError, ImportError):
        print("GTK 4 for Python is missing. Fedora: sudo dnf install python3-gobject gtk4  |  "
              "Ubuntu/Debian: sudo apt install python3-gi gir1.2-gtk-4.0", file=sys.stderr)
        return 1

    class Window(Gtk.ApplicationWindow):
        def __init__(self, app):
            super().__init__(application=app, title="Screen Color Modes")
            self.set_default_size(640, -1)
            self.raw = None
            self.rows = []
            self._pending = False

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            for side in ("top", "bottom", "start", "end"):
                getattr(root, f"set_margin_{side}")(18)
            self.set_child(root)

            title = Gtk.Label(xalign=0, use_markup=True,
                              label="<big><b>Screen color modes</b></big>")
            root.append(title)
            hint = Gtk.Label(xalign=0, wrap=True, label=(
                "Pick a color mode for each screen. Only the color mode changes: resolution, "
                "refresh rate, scale and position stay as they are."))
            hint.add_css_class("dim-label")
            root.append(hint)

            self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            frame = Gtk.Frame()
            frame.set_child(self.listbox)
            root.append(frame)

            self.keep = Gtk.CheckButton(label="Keep after restart (save for this group of screens)")
            self.keep.set_active(True)
            root.append(self.keep)

            buttons = Gtk.Box(spacing=8)
            apply_btn = Gtk.Button(label="Apply")
            apply_btn.add_css_class("suggested-action")
            apply_btn.connect("clicked", self.on_apply)
            restore_btn = Gtk.Button(label="Restore saved choices")
            restore_btn.connect("clicked", self.on_restore)
            reset_btn = Gtk.Button(label="Reset all to default")
            reset_btn.connect("clicked", self.on_reset)
            for b in (apply_btn, restore_btn, reset_btn):
                buttons.append(b)
            root.append(buttons)

            self.status = Gtk.Label(xalign=0, wrap=True, label="")
            root.append(self.status)

            footer = Gtk.Box(spacing=8)
            refresh_btn = Gtk.Button(label="Refresh")
            refresh_btn.connect("clicked", lambda *_: self.reload())
            launcher_btn = Gtk.Button(label="Add to app menu")
            launcher_btn.connect("clicked", self.on_launcher)
            footer.append(refresh_btn)
            footer.append(launcher_btn)
            root.append(footer)

            # Refresh the list by itself when screens are plugged in or out.
            try:
                _bus().signal_subscribe(None, IFACE, "MonitorsChanged", PATH, None,
                                        Gio.DBusSignalFlags.NONE, self._on_monitors_changed)
            except GLib.Error:
                pass
            self.reload()

        # ---- helpers ----
        def say(self, text):
            self.status.set_label(text)

        def _on_monitors_changed(self, *_args):
            if not self._pending:
                self._pending = True
                GLib.timeout_add(400, self._deferred_reload)

        def _deferred_reload(self):
            self._pending = False
            self.reload()
            return False

        def reload(self):
            try:
                self.raw = get_state()
            except GLib.Error as e:
                self.say("Could not read the display settings. This needs GNOME's display "
                         f"service (org.gnome.Mutter.DisplayConfig). {e.message}")
                return
            screens = parse_state(self.raw)
            child = self.listbox.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                self.listbox.remove(child)
                child = nxt
            self.rows = []
            for s in screens:
                choices = [(n, MODE_LABELS.get(MODE_NAMES.get(n), f"Unknown mode {n}"))
                           for n in s["supported"]]
                if s["current"] not in s["supported"]:
                    choices.append((s["current"], f"Unknown mode {s['current']} (current)"))
                index = [n for n, _ in choices].index(s["current"])

                row = Gtk.Box(spacing=12)
                for side in ("top", "bottom", "start", "end"):
                    getattr(row, f"set_margin_{side}")(10)
                text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
                name = Gtk.Label(xalign=0, use_markup=True,
                                 label=f"<b>{GLib.markup_escape_text(s['name'])}</b>")
                notes = [s["connector"]]
                if s["builtin"]:
                    notes.append("built-in")
                if not s["enabled"]:
                    notes.append("turned off, cannot be changed")
                elif len(choices) < 2:
                    notes.append("only the default mode is available")
                sub = Gtk.Label(xalign=0, label=", ".join(notes))
                sub.add_css_class("dim-label")
                text.append(name)
                text.append(sub)
                dd = Gtk.DropDown.new_from_strings([label for _, label in choices])
                dd.set_selected(index)
                dd.set_valign(Gtk.Align.CENTER)
                dd.set_sensitive(s["enabled"] and len(choices) > 1)
                row.append(text)
                row.append(dd)
                self.listbox.append(row)
                self.rows.append({"screen": s, "choices": choices, "dd": dd})
            if not self.rows:
                self.say("No screens found.")

        def selected(self, r):
            return r["choices"][r["dd"].get_selected()][0]

        def do_apply(self, wanted):
            if not wanted:
                self.say("Nothing to change.")
                return
            try:
                apply_config(self.raw, wanted, persistent=self.keep.get_active())
                self.say("Applied.")
            except (GLib.Error, RuntimeError) as e:
                self.say(f"Could not apply: {getattr(e, 'message', e)}")
            GLib.timeout_add(600, self._deferred_reload)

        # ---- buttons ----
        def on_apply(self, *_):
            wanted, saved = {}, load_saved()
            for r in self.rows:
                s = r["screen"]
                if not s["enabled"]:
                    continue
                num = self.selected(r)
                if num in MODE_NAMES:
                    saved[s["key"]] = MODE_NAMES[num]
                if num != s["current"]:
                    wanted[s["connector"]] = num
            try:
                store_saved(saved)
            except OSError:
                pass
            self.do_apply(wanted)

        def on_restore(self, *_):
            saved = load_saved()
            wanted = wanted_from_saved([r["screen"] for r in self.rows], saved)
            for r in self.rows:
                num = wanted.get(r["screen"]["connector"])
                if num is not None:
                    r["dd"].set_selected([n for n, _ in r["choices"]].index(num))
            if not wanted:
                self.say("Nothing saved for the connected screens, or they already match.")
                return
            self.do_apply(wanted)

        def on_reset(self, *_):
            self.do_apply(wanted_all_default([r["screen"] for r in self.rows]))

        def on_launcher(self, *_):
            try:
                install_launcher()
                self.say("Added. Search for \"Screen Color Modes\" in the app overview.")
            except OSError as e:
                self.say(f"Could not add it: {e}")

    app = Gtk.Application(application_id=APP_ID)
    app.connect("activate", lambda a: Window(a).present())
    return app.run([sys.argv[0]])


# --------------------------------------------------------------------------
# No-window modes
# --------------------------------------------------------------------------

def notify(text):
    print(text)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "Screen Color Modes", text], check=False)


def run_headless(kind):
    raw = get_state()
    screens = parse_state(raw)
    wanted = wanted_from_saved(screens, load_saved()) if kind == "saved" else wanted_all_default(screens)
    if not wanted:
        notify("Nothing to change.")
        return 0
    apply_config(raw, wanted, persistent=True)
    notify("Color modes restored." if kind == "saved" else "All screens set to default.")
    return 0


def main():
    args = sys.argv[1:]
    try:
        if "--install-launcher" in args:
            print("Created", install_launcher())
            return 0
        if "--apply-saved" in args:
            return run_headless("saved")
        if "--reset-default" in args:
            return run_headless("default")
        return run_gui()
    except (GLib.Error, RuntimeError) as e:
        print("Error:", getattr(e, "message", e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
