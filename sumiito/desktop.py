"""Desktop host. Only the bundled local documents receive a narrow API bridge."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from . import agents, startup
from .app import export_definition, load_definition
from .store import configure
from .tools import redact


def enable_glass(window):
    """Ask DWM to composite the WebView's alpha without dimming text and controls."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes as wt

    from System import Action
    from System.Drawing import Color

    class BlurBehind(ctypes.Structure):
        _fields_ = [
            ("flags", wt.DWORD),
            ("enable", wt.BOOL),
            ("region", wt.HANDLE),
            ("transition", wt.BOOL),
        ]

    def apply():
        form = window.native
        hwnd = wt.HWND(form.Handle.ToInt64())
        dwm, gdi = ctypes.windll.dwmapi, ctypes.windll.gdi32
        # DWMWA_SYSTEMBACKDROP_TYPE / DWMSBT_NONE. A Win11 Mica backdrop
        # otherwise fills the pixels that WebView2 leaves transparent.
        dwm.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(ctypes.c_int(1)), 4)
        gdi.CreateRectRgn.restype = wt.HANDLE
        region = gdi.CreateRectRgn(0, 0, -1, -1)
        try:
            blur = BlurBehind(3, True, region, False)
            if dwm.DwmEnableBlurBehindWindow(hwnd, ctypes.byref(blur)) == 0:
                form.BackColor = Color.Black
                form.Invalidate(True)
        finally:
            if region:
                gdi.DeleteObject(wt.HANDLE(region))

    window.native.Invoke(Action(apply))


class Bridge:
    def __init__(self, desktop, mode):
        self._desktop = desktop
        self._mode = mode

    def call(self, action, args):
        try:
            return {"ok": True, "data": self._desktop.handle(self._mode, action, args)}
        except Exception as exc:
            return {"ok": False, "error": redact(str(exc))}


class Desktop:
    def __init__(self, app, webview):
        self.app, self.webview = app, webview
        entry = "index.html" if sys.platform == "win32" else "webkit.html"
        self.index = Path(__file__).with_name("static") / entry
        if not self.index.is_file():
            raise RuntimeError(
                "GUI が未ビルドです。npm --prefix frontend ci と npm --prefix frontend run build を実行してください。"
            )
        self.windows = {}
        self.closing = False
        self.resume = None
        self.lock = threading.RLock()
        self.position = app.state()["settings"].get("position")
        self.expanded = bool(app.state()["messages"])
        self.screens = []
        self.pending_size = None
        self.layout_size = None
        self.chat_visible = False

    def bounds(self, config, widget=False):
        size = config["widget_size"]
        if not self.screens:
            self.screens = self.webview.screens
        screen = next((s for s in self.screens if s.x == 0 and s.y == 0), self.screens[0])
        if self.position:
            x, y = self.position
            host = next(
                (s for s in self.screens if s.x <= x < s.x + s.width and s.y <= y < s.y + s.height), None
            )
            if host:
                screen = host
            else:
                self.position = None
        if not self.position:
            self.position = [screen.x + screen.width - size - 20, screen.y + screen.height - size - 72]
        x, y = self.position
        width = size if widget else min(config["chat_width"], screen.width)
        height = (
            size if widget else min(config["chat_height"] if self.expanded else 152, screen.height - 68)
        )
        x = max(screen.x, min(x + size - width, screen.x + screen.width - width))
        y = max(screen.y, min(y + size - height, screen.y + screen.height - height))
        return dict(x=x, y=y, width=width, height=height)

    def arrange(self, config):
        if "chat" not in self.windows:
            return
        window = self.windows["chat"]
        rect = self.bounds(config)
        self.layout_size = (rect["width"], rect["height"])
        window.resize(*self.layout_size)
        window.move(rect["x"], rect["y"])

    def create(self, mode):
        with self.lock:
            if mode in self.windows:
                self.windows[mode].show()
                self.windows[mode].restore()
                return
            options = {}
            config = self.app.state()["settings"]
            if mode in {"chat", "widget"}:
                small = mode == "widget"
                options = dict(
                    **self.bounds(config, small),
                    min_size=(28, 28) if small else (320, 136),
                    frameless=True,
                    transparent=True,
                    shadow=False,
                    resizable=not small,
                    easy_drag=False,
                    focus=not small,
                    text_select=not small,
                )
                if not small:
                    self.layout_size = (options["width"], options["height"])
            else:
                options = dict(width=1140, height=760, min_size=(740, 560), text_select=True)
            title = {
                "widget": "Sumiito",
                "chat": "Sumiito（すみいと）",
                "editor": "Sumiito ・ エージェント編集",
            }[mode]
            window = self.webview.create_window(
                title,
                url=self.index.resolve().as_uri() + f"#{mode}&alpha={config['transparency']}",
                js_api=Bridge(self, mode),
                background_color="#F8F8F4",
                on_top=config["topmost"],
                **options,
            )
            self.windows[mode] = window

            def closed():
                self.windows.pop(mode, None)
                if mode == "widget":
                    self.quit()
                elif mode == "chat" and not self.closing:
                    self.chat_visible = False
                    self.resume = self.app.tid
                    self.app.close()
                    self.windows["widget"].show()

            window.events.closed += closed
            if mode in {"chat", "widget"}:

                def fit_frame():
                    # WinForms changes the initial client size when the caption is removed.
                    if mode == "widget":
                        window.resize(config["widget_size"], config["widget_size"])
                    else:
                        self.arrange(config)
                    enable_glass(window)

                window.events.loaded += fit_frame
            if mode == "chat":

                def resized(width, height):
                    if (
                        self.closing
                        or width < 320
                        or height < 136
                        or self.layout_size == (width, height)
                    ):
                        return
                    values = {"chat_width": min(width, 760)}
                    if height >= 360:
                        values["chat_height"] = min(height, 900)
                    if self.pending_size:
                        self.pending_size.cancel()
                    self.pending_size = threading.Timer(
                        0.25, self.app.dispatch, args=("settings", values)
                    )
                    self.pending_size.daemon = True
                    self.pending_size.start()

                window.events.resized += resized

    def quit(self):
        if self.closing:
            return
        self.closing = True
        if self.chat_visible and "chat" in self.windows:
            self.remember_corner()
        self.app.close()
        if self.pending_size and self.pending_size.is_alive():
            self.pending_size.join(0.5)
        if self.position:
            with self.app.store.connect() as db:
                configure(db, position=self.position)
        for window in list(self.windows.values())[::-1]:
            window.destroy()

    def remember_corner(self):
        chat = self.windows["chat"]
        size = self.app.state()["settings"]["widget_size"]
        self.position = [chat.x + chat.width - size, chat.y + chat.height - size]

    def handle(self, mode, action, args):
        if self.closing:
            return
        if action == "startup":
            if mode != "chat":
                raise ValueError("自動起動は小窓の設定から変更してください。")
            if "enabled" in args:
                return startup.set_enabled(args["enabled"])
            return startup.enabled()
        if action in {"chat", "editor"}:
            if action == "chat" and self.resume and not self.app.tid:
                if any(t["id"] == self.resume for t in self.app.state()["threads"]):
                    self.app.start(self.resume)
                self.resume = None
            if action == "chat" and "chat" in self.windows:
                self.arrange(self.app.state()["settings"])
            self.create(action)
            if action == "chat":
                self.chat_visible = True
                self.windows["widget"].hide()
        elif action == "layout":
            expanded = args.get("expanded") is True
            if expanded != self.expanded:
                if self.chat_visible:
                    self.remember_corner()
                self.expanded = expanded
                if self.chat_visible:
                    self.arrange(self.app.state()["settings"])
        elif action == "collapse":
            widget = self.windows["widget"]
            config = self.app.state()["settings"]
            self.remember_corner()
            self.chat_visible = False
            rect = self.bounds(config, True)
            widget.move(rect["x"], rect["y"])
            widget.show()
            self.windows["chat"].hide()
        elif action == "drag":
            self.position = [int(args["x"]), int(args["y"])]
            self.windows["widget"].move(*self.position)
        elif action == "quit":
            self.quit()
        elif action in {"folder", "import", "export"}:
            window, dialog = self.windows[mode], self.webview.FileDialog
            if action == "folder":
                paths = window.create_file_dialog(dialog.FOLDER)
            else:
                options = {"file_types": ("JSON (*.json)",)}
                if action == "export":
                    agents.validate(args["definition"])
                    options["save_filename"] = args["definition"]["id"] + ".json"
                paths = window.create_file_dialog(
                    dialog.OPEN if action == "import" else dialog.SAVE, **options
                )
            if not paths:
                return None
            path = paths if isinstance(paths, str) else paths[0]
            if action == "import":
                return load_definition(path)
            if action == "export":
                export_definition(args["definition"], path)
                return True
            return path
        else:
            result = self.app.dispatch(action, args)
            if action == "settings" and "topmost" in args:
                for window in list(self.windows.values()):
                    window.on_top = args["topmost"]
            if (
                action == "settings"
                and {"chat_width", "chat_height", "widget_size", "transparency"} & args.keys()
            ):
                if self.pending_size:
                    self.pending_size.cancel()
                config = self.app.state()["settings"]
                self.arrange(config)
                if "widget" in self.windows:
                    w = self.windows["widget"]
                    w.resize(config["widget_size"], config["widget_size"])
                    if self.chat_visible:
                        w.hide()
                    w.run_js(
                        f"document.documentElement.style.setProperty('--surface','{1 - config['transparency'] / 100}')"
                    )
            return result


def launch(app):
    try:
        import webview
    except ImportError:
        raise RuntimeError('GUI には python -m pip install -e ".[gui]" が必要です。') from None
    desktop = Desktop(app, webview)
    desktop.create("widget")
    webview.start()
