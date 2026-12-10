#!/usr/bin/env python3
"""Помощник Wolly: окно с переходами к сервисам.

Сейчас подключён сервис отложенной отправки в канал. Он живёт отдельно,
в AutoSendChannel: помощник только ставит задачу и показывает статус.
Новые сервисы добавляются в HOME_SERVICES.
"""

from __future__ import annotations

import base64
import calendar
import ctypes
import math
import sys
import threading
import tkinter as tk
import webbrowser
from urllib.parse import urlparse
import tkinter.font as tkfont
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import bitrix_api as core
from autosend_client import AutoSendClient, AutoSendError

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
HOME_SERVICES = (
    ("Отправить отложенное сообщение в канал", "show_composer"),
)
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
MAX_IMAGE_BYTES = 20 * 1024 * 1024
def _font_dir() -> Path:
    bundled = ROOT / "fonts"
    shared = ROOT.parent / "WollyWeb" / "web" / "fonts"
    for candidate in (bundled, shared):
        if (candidate / "Montserrat" / "Montserrat-Regular.ttf").is_file():
            return candidate
    return bundled


FONT_DIR = _font_dir()
FONT_TITLE = "LT Wave"
FONT_UI = "Montserrat"


def icon_font() -> str:
    return "Segoe MDL2 Assets" if sys.platform == "win32" else "Helvetica"


def icon_clip() -> str:
    return "\uE16C" if sys.platform == "win32" else "\u2398"


def icon_close() -> str:
    return "\uE711" if sys.platform == "win32" else "\u2715"


def icon_chevron() -> str:
    return "\uE70D" if sys.platform == "win32" else "\u2304"


def prepare_display() -> int:
    if sys.platform != "win32":
        return 96
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
    try:
        return max(96, int(ctypes.windll.user32.GetDpiForSystem()))
    except Exception:
        return 96


def load_brand_fonts() -> None:
    files = [
        FONT_DIR / "LT_wave" / "LTWave-Regular.otf",
        FONT_DIR / "Montserrat" / "Montserrat-Regular.ttf",
        FONT_DIR / "Noto_Serif" / "NotoSerif-Regular.ttf",
    ]
    present = [path for path in files if path.is_file()]
    if sys.platform == "win32":
        add_font = ctypes.windll.gdi32.AddFontResourceExW
        add_font.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
        add_font.restype = ctypes.c_int
        for path in present:
            add_font(str(path), 0x10, None)
        return
    if sys.platform != "darwin":
        return
    try:
        core_foundation = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        core_text = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreText.framework/CoreText")
        core_foundation.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
        core_foundation.CFURLCreateFromFileSystemRepresentation.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool,
        ]
        core_text.CTFontManagerRegisterFontsForURL.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p),
        ]
        core_text.CTFontManagerRegisterFontsForURL.restype = ctypes.c_bool
        for path in present:
            raw = str(path).encode("utf-8")
            url = core_foundation.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), False)
            error = ctypes.c_void_p()
            core_text.CTFontManagerRegisterFontsForURL(url, 1, ctypes.byref(error))
    except Exception:
        return


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {
            "webhook_url": "",
            "timezone": "Europe/Moscow",
            "services": {"autosend": {"url": "http://127.0.0.1:18787", "token": "", "configured": False}},
        }
    data = core.load_json(CONFIG_PATH, {})
    data.setdefault("webhook_url", "")
    data.setdefault("timezone", "Europe/Moscow")
    services = data.setdefault("services", {})
    autosend = services.setdefault("autosend", {})
    autosend.setdefault("url", "http://127.0.0.1:18787")
    autosend.setdefault("token", "")
    autosend.setdefault("configured", False)
    return data


def save_config(config: dict) -> None:
    core.save_json(CONFIG_PATH, config)


class ThinScrollbar(tk.Canvas):
    def __init__(self, parent: tk.Misc, command) -> None:
        super().__init__(parent, width=4, bg="#ffffff", highlightthickness=0, bd=0)
        self._command = command
        self._first = 0.0
        self._last = 1.0
        self._drag_offset = 0
        self.bind("<Configure>", lambda _event: self._redraw())
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)

    def set(self, first: str, last: str) -> None:
        self._first = float(first)
        self._last = float(last)
        self._redraw()

    def _span(self) -> tuple[int, int] | None:
        if self._last - self._first >= 0.999:
            return None
        height = max(self.winfo_height(), 1)
        top = int(self._first * height)
        bottom = int(self._last * height)
        if bottom - top < 28:
            bottom = min(height, top + 28)
        return top, bottom

    def _redraw(self) -> None:
        self.delete("thumb")
        span = self._span()
        if span is None:
            return
        top, bottom = span
        self.create_rectangle(1, top + 2, 3, max(top + 4, bottom - 2), fill="#d7dae2", outline="", tags="thumb")

    def _on_press(self, event: tk.Event) -> None:
        span = self._span()
        if span and span[0] <= event.y <= span[1]:
            self._drag_offset = event.y - span[0]
            return
        self._drag_offset = 14
        self._move(event.y)

    def _on_drag(self, event: tk.Event) -> None:
        self._move(event.y)

    def _move(self, y: int) -> None:
        height = max(self.winfo_height(), 1)
        thumb = max((self._last - self._first) * height, 28)
        top = min(max(y - self._drag_offset, 0), height - thumb)
        self._command("moveto", top / height)


class App(tk.Tk):
    def __init__(self) -> None:
        self._dpi = prepare_display()
        load_brand_fonts()
        super().__init__()
        if sys.platform == "win32":
            self.tk.call("tk", "scaling", self._dpi / 72)
        self.withdraw()
        self.title("Помощник Wolly")
        icon_path = ROOT / "wolly.png"
        if icon_path.exists():
            self._icon = tk.PhotoImage(file=str(icon_path))
            self.iconphoto(True, self._icon)
        self.geometry("768x774")
        self.minsize(560, 560)
        self.configure(bg="#ffffff")
        self.config_data = load_config()
        self.image_paths: list[Path] = []
        self.channels: list[tuple[str, str]] = []

        ink = "#020b12"
        muted = "#8a9099"
        line = "#e6e8ee"
        yellow = "#FED141"
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", background="#ffffff", foreground=ink, font=(FONT_UI, 10))
        style.configure("TFrame", background="#ffffff")
        style.configure("TLabel", background="#ffffff", foreground=ink, font=(FONT_UI, 10))
        style.configure("Caption.TLabel", foreground=muted, font=(FONT_UI, 9))
        style.configure("Title.TLabel", foreground=ink, font=(FONT_TITLE, 18))
        style.configure("Flat.TEntry", fieldbackground="#ffffff", borderwidth=0, relief="flat", padding=8, font=(FONT_UI, 10))
        style.layout("Flat.TEntry", [("Entry.padding", {"sticky": "nswe", "children": [("Entry.textarea", {"sticky": "nswe"})]})])
        style.configure("TButton", background="#ffffff", foreground=ink, bordercolor=line, lightcolor=line, darkcolor=line, padding=(12, 6), font=(FONT_UI, 10))
        style.map("TButton", background=[("active", "#f7f8fa")])
        style.configure("Accent.TButton", background=yellow, foreground=ink, bordercolor=yellow, lightcolor=yellow, darkcolor=yellow, padding=(14, 6))
        style.map("Accent.TButton", background=[("active", "#FBD872")])
        style.configure("TRadiobutton", background="#ffffff", font=(FONT_UI, 10))
        style.configure("Queue.Treeview", background="#ffffff", fieldbackground="#ffffff", borderwidth=0, relief="flat", rowheight=28, font=(FONT_UI, 10))
        style.configure("Queue.Treeview.Heading", background="#ffffff", foreground=muted, borderwidth=0, relief="flat", font=(FONT_UI, 9))
        style.layout("Queue.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.map("Queue.Treeview", background=[("selected", "#f4f1d8")])
        style.layout("TButton", [("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})])

        self._ink = ink
        self._muted = muted
        self._line = line
        self.home = tk.Frame(self, bg="#ffffff")
        self._build_home()
        self.setup = tk.Frame(self, bg="#ffffff")
        self._build_setup()
        if self._connection_ready():
            self.home.pack(fill="both", expand=True)
        else:
            self.setup.pack(fill="both", expand=True)

        shell = tk.Frame(self, bg="#ffffff")
        self.composer = shell
        canvas = tk.Canvas(shell, bg="#ffffff", highlightthickness=0, borderwidth=0)
        scrollbar = ThinScrollbar(shell, command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y", padx=(0, 6), pady=8)
        canvas.pack(side="left", fill="both", expand=True)
        root = ttk.Frame(canvas, padding=(28, 22, 28, 18))
        window_id = canvas.create_window((0, 0), window=root, anchor="nw")
        root.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window_id, width=event.width))
        self._composer_canvas = canvas

        def on_mousewheel(event: tk.Event) -> None:
            if shell.winfo_ismapped():
                canvas.yview_scroll(int(-event.delta / 120), "units")

        self.bind_all("<MouseWheel>", on_mousewheel, add="+")
        back = tk.Label(
            root,
            text="На главную",
            fg=muted,
            bg="#ffffff",
            cursor="hand2",
            font=(FONT_UI, 9, "underline"),
        )
        back.pack(anchor="w")
        back.bind("<Button-1>", lambda _event: self.show_home())
        ttk.Label(root, text="Помощник Wolly", style="Title.TLabel").pack(anchor="w", pady=(8, 0))

        def caption(parent: ttk.Frame, text: str) -> None:
            ttk.Label(parent, text=text, style="Caption.TLabel").pack(anchor="w", pady=(16, 6))

        def thin(parent: tk.Misc, pack: bool = True) -> tk.Frame:
            box = tk.Frame(parent, bg="#ffffff", highlightthickness=1, highlightbackground=line, highlightcolor=line, bd=0)
            if pack:
                box.pack(fill="x")
            return box

        webhook_help = tk.Text(
            root,
            height=2,
            wrap="word",
            bd=0,
            bg="#ffffff",
            fg=muted,
            font=(FONT_UI, 9),
            highlightthickness=0,
            cursor="arrow",
            padx=0,
            pady=0,
        )
        webhook_help.pack(anchor="w", fill="x", pady=(16, 6))
        webhook_help.insert("1.0", "Вебхук (это ключ, с помощью которого я смогу отправить сообщение от твоего имени) ")
        help_url = str(self.config_data.get("webhook_help_url") or "").strip()
        if help_url:
            webhook_help.insert("end", "инструкция", "link")
            webhook_help.tag_configure("link", foreground="#FED141", underline=True, font=(FONT_UI, 9, "underline"))
            webhook_help.tag_bind(
                "link",
                "<Button-1>",
                lambda _event, url=help_url: webbrowser.open(url),
            )
            webhook_help.tag_bind("link", "<Enter>", lambda _event: webhook_help.configure(cursor="hand2"))
            webhook_help.tag_bind("link", "<Leave>", lambda _event: webhook_help.configure(cursor="arrow"))
        webhook_help.bind("<Key>", lambda _event: "break")
        webhook_row = ttk.Frame(root)
        webhook_row.pack(fill="x")
        self.webhook = tk.StringVar(value=str(self.config_data.get("webhook_url") or ""))
        webhook_box = thin(webhook_row, pack=False)
        webhook_box.pack(side="left", fill="x", expand=True, padx=(0, 8))
        webhook_entry = tk.Entry(
            webhook_box,
            textvariable=self.webhook,
            font=(FONT_UI, 10),
            bg="#ffffff",
            fg=ink,
            relief="flat",
            bd=0,
            highlightthickness=0,
            insertbackground=ink,
        )
        webhook_entry.pack(fill="x", padx=8, pady=6)
        webhook_box.bind("<Button-1>", lambda _event: webhook_entry.focus_set())
        self.enable_clipboard(webhook_entry)
        ttk.Button(webhook_row, text="Проверить", command=self.check_webhook).pack(side="left")
        self.who = tk.StringVar(value="")
        ttk.Label(root, textvariable=self.who, style="Caption.TLabel").pack(anchor="w", pady=(6, 0))

        caption(root, "Канал")
        channel_row = ttk.Frame(root)
        channel_row.pack(fill="x")
        self.channel = tk.StringVar()
        self.channel_id = ""
        channel_box = thin(channel_row, pack=False)
        channel_box.pack(side="left", fill="x", expand=True, padx=(0, 8))
        channel_inner = tk.Frame(channel_box, bg="#ffffff", cursor="hand2")
        channel_inner.pack(fill="x")
        channel_label = tk.Label(
            channel_inner,
            textvariable=self.channel,
            bg="#ffffff",
            fg=ink,
            anchor="w",
            font=(FONT_UI, 10),
            padx=8,
            pady=6,
            cursor="hand2",
        )
        channel_label.pack(side="left", fill="x", expand=True)
        channel_arrow = tk.Label(
            channel_inner,
            text=icon_chevron(),
            bg="#ffffff",
            fg=muted,
            font=(icon_font(), 8),
            padx=8,
            cursor="hand2",
        )
        channel_arrow.pack(side="right")
        self._channel_anchor = channel_box
        for widget in (channel_box, channel_inner, channel_label, channel_arrow):
            widget.bind("<Button-1>", lambda _event: self.open_channels())
        ttk.Button(channel_row, text="Обновить", command=self.load_channels).pack(side="left")

        caption(root, "Текст")
        text_box = thin(root)
        self.text = tk.Text(
            text_box, height=6, wrap="word", font=(FONT_UI, 10),
            relief="flat", bd=0, padx=10, pady=8, bg="#ffffff", fg=ink, insertbackground=ink,
            highlightthickness=0,
        )
        self.text.pack(fill="both", expand=True)
        self.enable_clipboard(self.text)

        picture = ttk.Frame(root)
        picture.pack(fill="x", pady=(8, 0))

        def glyph(parent: ttk.Frame, symbol: str, command) -> tk.Button:
            return tk.Button(
                parent,
                text=symbol,
                command=command,
                font=(icon_font(), 14),
                fg=muted,
                bg="#ffffff",
                activeforeground=muted,
                activebackground="#ffffff",
                relief="flat",
                bd=0,
                highlightthickness=0,
                cursor="hand2",
                padx=4,
                pady=0,
            )

        glyph(picture, icon_clip(), self.attach_image).pack(side="left")
        self.image_list = ttk.Frame(picture)
        self.image_list.pack(side="left", fill="x", expand=True)

        caption(root, "Когда отправить")
        when = ttk.Frame(root)
        when.pack(fill="x")
        zone = core.timezone_of({"timezone": "Europe/Moscow"})
        now = datetime.now(zone)
        self.date = tk.StringVar(value=now.strftime("%Y-%m-%d"))
        self.time = tk.StringVar(value=now.strftime("%H:%M"))
        date_box = thin(when, pack=False)
        date_box.pack(side="left")
        date_label = tk.Label(
            date_box,
            textvariable=self.date,
            bg="#ffffff",
            fg=ink,
            font=(FONT_UI, 10),
            padx=8,
            pady=6,
            cursor="hand2",
        )
        date_label.pack()
        date_box.bind("<Button-1>", lambda _event: self.open_calendar(date_box))
        date_label.bind("<Button-1>", lambda _event: self.open_calendar(date_box))
        time_box = thin(when, pack=False)
        time_box.pack(side="left", padx=(8, 0))
        time_entry = tk.Entry(
            time_box,
            textvariable=self.time,
            width=6,
            font=(FONT_UI, 10),
            bg="#ffffff",
            fg=ink,
            relief="flat",
            bd=0,
            highlightthickness=0,
            insertbackground=ink,
        )
        time_entry.pack(padx=8, pady=6)
        time_box.bind("<Button-1>", lambda _event: time_entry.focus_set())
        self.attach_time_mask(time_entry)

        actions = ttk.Frame(root)
        actions.pack(fill="x", pady=(18, 0))
        ttk.Button(actions, text="Добавить в очередь", style="Accent.TButton", command=self.enqueue).pack(side="left")
        ttk.Button(actions, text="Отправить сейчас", command=self.send_now).pack(side="left", padx=8)

        caption(root, "Очередь")
        queue_box = thin(root)
        self.queue = ttk.Treeview(
            queue_box,
            columns=("when", "channel", "channel_id", "text", "status"),
            show="headings",
            height=5,
            style="Queue.Treeview",
        )
        for key, title, width in (
            ("when", "Когда", 150),
            ("channel", "Канал", 160),
            ("channel_id", "ID", 100),
            ("text", "Текст", 220),
            ("status", "Статус", 90),
        ):
            self.queue.heading(key, text=title)
            self.queue.column(key, width=width, anchor="w")
        self.queue.pack(fill="both", expand=True, padx=1, pady=1)
        self.center_on_primary()
        self.deiconify()
        if sys.platform == "darwin":
            self.lift()
            self.focus_force()
        if self._connection_ready():
            self.refresh_server_status()

    def center_on_primary(self) -> None:
        self.update_idletasks()
        scale = self._dpi / 96
        width = int(768 * scale)
        height = int(774 * scale)
        if sys.platform == "win32":
            from ctypes import wintypes

            area = wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0)
            area_left, area_top = area.left, area.top
            area_width = area.right - area.left
            area_height = area.bottom - area.top
        else:
            area_left, area_top = 0, 0
            area_width = self.winfo_screenwidth()
            area_height = self.winfo_screenheight()
        height = min(height, max(int(560 * scale), area_height - int(24 * scale)))
        width = min(width, area_width - int(24 * scale))
        x = area_left + max(0, (area_width - width) // 2)
        y = area_top + max(0, (area_height - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def enable_clipboard(self, widget: tk.Misc) -> None:
        def selected() -> str | None:
            try:
                return widget.selection_get()
            except tk.TclError:
                return None

        def remove_selection() -> None:
            try:
                widget.delete("sel.first", "sel.last")
            except tk.TclError:
                return

        def paste() -> None:
            try:
                text = widget.clipboard_get()
            except tk.TclError:
                return
            remove_selection()
            widget.insert("insert", text)

        def copy() -> None:
            text = selected()
            if not text:
                return
            widget.clipboard_clear()
            widget.clipboard_append(text)

        def cut() -> None:
            copy()
            remove_selection()

        def select_all() -> None:
            if widget.winfo_class() == "Text":
                widget.tag_add("sel", "1.0", "end")
                return
            widget.selection_range(0, "end")
            widget.icursor("end")

        shortcuts = {9: paste, 8: copy, 7: cut, 0: select_all} if sys.platform == "darwin" else {86: paste, 67: copy, 88: cut, 65: select_all}

        def on_shortcut(event: tk.Event) -> str:
            action = shortcuts.get(event.keycode)
            if action is None:
                return ""
            action()
            return "break"

        menu = tk.Menu(widget, tearoff=0)
        menu.add_command(label="Вставить", command=paste)
        menu.add_command(label="Копировать", command=copy)
        menu.add_command(label="Вырезать", command=cut)

        def popup(event: tk.Event) -> str:
            widget.focus_set()
            menu.tk_popup(event.x_root, event.y_root)
            return "break"

        widget.bind("<<Paste>>", lambda _event: (paste(), "break")[1])
        widget.bind("<Command-KeyPress>" if sys.platform == "darwin" else "<Control-KeyPress>", on_shortcut)
        widget.bind("<Button-3>", popup)
        if sys.platform == "darwin":
            widget.bind("<Button-2>", popup)
            widget.bind("<Control-Button-1>", popup)

    def attach_time_mask(self, entry: tk.Entry) -> None:
        def format_time(_event: tk.Event | None = None) -> None:
            if getattr(entry, "_formatting", False):
                return
            digits = "".join(char for char in entry.get() if char.isdigit())[:4]
            if len(digits) >= 2:
                digits = f"{min(int(digits[:2]), 23):02d}" + digits[2:]
            if len(digits) == 4:
                digits = digits[:2] + f"{min(int(digits[2:]), 59):02d}"
            text = digits[:2] + ":" + digits[2:] if len(digits) > 2 else digits
            entry._formatting = True
            entry.delete(0, "end")
            entry.insert(0, text)
            entry.icursor("end")
            entry._formatting = False

        entry.bind("<KeyRelease>", format_time)
        entry.bind("<FocusOut>", format_time)

    def open_calendar(self, anchor: tk.Widget) -> None:
        existing = getattr(self, "_calendar", None)
        if existing is not None and existing.winfo_exists():
            existing.destroy()
            return
        try:
            current = datetime.strptime(self.date.get().strip(), "%Y-%m-%d").date()
        except ValueError:
            current = datetime.now(core.timezone_of({"timezone": "Europe/Moscow"})).date()
        shown = {"year": current.year, "month": current.month}
        popup = tk.Toplevel(self)
        popup.overrideredirect(True)
        popup.configure(bg="#ffffff", highlightthickness=1, highlightbackground=self._line, highlightcolor=self._line)
        self._calendar = popup
        months = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь")
        header = tk.Frame(popup, bg="#ffffff")
        header.pack(fill="x", padx=6, pady=(6, 2))
        title = tk.Label(header, bg="#ffffff", fg=self._ink, font=(FONT_UI, 9))
        days = tk.Frame(popup, bg="#ffffff")
        days.pack(padx=6, pady=(0, 6))

        def shift(delta: int) -> None:
            month = shown["month"] + delta
            year = shown["year"]
            if month < 1:
                month = 12
                year -= 1
            elif month > 12:
                month = 1
                year += 1
            shown["month"] = month
            shown["year"] = year
            draw()

        def choose(day: int) -> None:
            self.date.set(f"{shown['year']:04d}-{shown['month']:02d}-{day:02d}")
            popup.destroy()

        def draw() -> None:
            title.configure(text=f"{months[shown['month'] - 1]} {shown['year']}")
            for child in days.winfo_children():
                child.destroy()
            for column, name in enumerate(("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")):
                tk.Label(days, text=name, bg="#ffffff", fg=self._muted, font=(FONT_UI, 8), width=3).grid(row=0, column=column)
            for row, week in enumerate(calendar.monthcalendar(shown["year"], shown["month"]), start=1):
                for column, day in enumerate(week):
                    if day == 0:
                        tk.Label(days, text="", bg="#ffffff", width=3).grid(row=row, column=column)
                        continue
                    selected = day == current.day and shown["month"] == current.month and shown["year"] == current.year
                    tk.Button(
                        days,
                        text=str(day),
                        command=lambda picked=day: choose(picked),
                        bg="#FED141" if selected else "#ffffff",
                        fg=self._ink,
                        activebackground="#FBD872",
                        activeforeground=self._ink,
                        relief="flat",
                        bd=0,
                        highlightthickness=0,
                        font=(FONT_UI, 9),
                        width=3,
                        cursor="hand2",
                    ).grid(row=row, column=column, padx=1, pady=1)

        tk.Button(header, text="‹", command=lambda: shift(-1), bg="#ffffff", fg=self._muted, relief="flat", bd=0, highlightthickness=0, cursor="hand2").pack(side="left")
        title.pack(side="left", expand=True)
        tk.Button(header, text="›", command=lambda: shift(1), bg="#ffffff", fg=self._muted, relief="flat", bd=0, highlightthickness=0, cursor="hand2").pack(side="right")
        draw()
        popup.update_idletasks()
        popup.geometry(f"+{anchor.winfo_rootx()}+{anchor.winfo_rooty() + anchor.winfo_height() + 4}")

        def close_outside(event: tk.Event) -> None:
            if not popup.winfo_exists():
                return
            if str(event.widget).startswith(str(popup)):
                return
            popup.destroy()

        binding = self.bind_all("<Button-1>", close_outside, add="+")
        popup.bind("<Escape>", lambda _event: popup.destroy())
        popup.bind("<Destroy>", lambda _event: self.unbind_all("<Button-1>", binding), add="+")

    def _speech_bubble(self, parent: tk.Misc) -> tk.Canvas:
        text = "Привет! Я твой помощник Wolly и вот что я умею!"
        measure = tkfont.Font(family=FONT_UI, size=12)
        width = 250
        line_height = measure.metrics("linespace")
        words = text.split()
        lines: list[str] = []
        current = ""
        for word in words:
            trial = word if not current else f"{current} {word}"
            if measure.measure(trial) <= width:
                current = trial
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        text_w = max(measure.measure(line) for line in lines)
        text_h = line_height * len(lines)
        pad_x, pad_y = 16, 14
        tail_w, tail_h = 12, 14
        radius = 16
        box_w = text_w + pad_x * 2
        box_h = text_h + pad_y * 2
        canvas = tk.Canvas(
            parent,
            width=tail_w + box_w + 2,
            height=box_h + 2,
            bg="#ffffff",
            highlightthickness=0,
            bd=0,
        )
        left = tail_w
        top = 1
        right = left + box_w
        bottom = top + box_h
        points: list[float] = []
        steps = 8
        corners = (
            (right - radius, top + radius, -90),
            (right - radius, bottom - radius, 0),
            (left + radius, bottom - radius, 90),
            (left + radius, top + radius, 180),
        )
        for center_x, center_y, start in corners:
            for step in range(steps + 1):
                angle = math.radians(start + step * (90 / steps))
                points.extend((center_x + radius * math.cos(angle), center_y + radius * math.sin(angle)))
        canvas.create_polygon(points, smooth=False, fill="#ffffff", outline=self._line, width=1)
        mid = (top + bottom) / 2
        canvas.create_polygon(
            left - tail_w + 1, mid,
            left + 1, mid - tail_h / 2,
            left + 1, mid + tail_h / 2,
            fill="#ffffff",
            outline=self._line,
            width=1,
        )
        canvas.create_line(left + 1, mid - tail_h / 2 + 1, left + 1, mid + tail_h / 2 - 1, fill="#ffffff", width=2)
        canvas.create_text(
            left + pad_x,
            top + pad_y,
            text="\n".join(lines),
            anchor="nw",
            fill=self._ink,
            font=(FONT_UI, 12),
        )
        return canvas

    def _build_home(self) -> None:
        status = tk.Frame(self.home, bg="#ffffff")
        status.place(x=16, y=14, anchor="nw")
        self._server_mark = tk.Label(status, text="", bg="#ffffff", font=(FONT_UI, 12))
        self._server_mark.pack(side="left")
        self._server_status = tk.Label(status, text="", bg="#ffffff", font=(FONT_UI, 10))
        self._server_status.pack(side="left", padx=(6, 0))
        self._server_config_link = tk.Label(
            status,
            text="проверить конфиг",
            bg="#ffffff",
            fg="#d1242f",
            cursor="hand2",
            font=(FONT_UI, 10, "underline"),
        )
        self._server_config_link.pack(side="left", padx=(8, 0))
        self._server_config_link.bind("<Button-1>", lambda _event: self.show_setup())
        self._server_config_link.pack_forget()
        body = tk.Frame(self.home, bg="#ffffff")
        body.place(relx=0.5, rely=0.4, anchor="center")
        row = tk.Frame(body, bg="#ffffff")
        row.pack()
        if getattr(self, "_icon", None) is not None:
            self._robot = self._icon.subsample(2, 2)
            tk.Label(row, image=self._robot, bg="#ffffff").pack(side="left", anchor="center", padx=(0, 2))
        self._speech_bubble(row).pack(side="left", anchor="center")
        for index, (title, action) in enumerate(HOME_SERVICES):
            link = tk.Label(
                body,
                text=title,
                fg=self._ink,
                bg="#ffffff",
                cursor="hand2",
                font=(FONT_UI, 11),
                padx=8,
                pady=4,
            )
            link.pack(pady=(28 if index == 0 else 8, 0))

            def open_service(_event=None, label=link, name=action) -> None:
                label.configure(bg="#f3f4f6")
                self.after(180, lambda: getattr(self, name)())

            link.bind("<Button-1>", open_service)

    def _connection_ready(self) -> bool:
        autosend = (self.config_data.get("services") or {}).get("autosend") or {}
        return bool(autosend.get("configured")) and bool(str(autosend.get("url") or "").strip()) and bool(str(autosend.get("token") or "").strip())

    def _service_endpoint(self) -> tuple[str, str, str]:
        autosend = (self.config_data.get("services") or {}).get("autosend") or {}
        parsed = urlparse(str(autosend.get("url") or "http://127.0.0.1:18787"))
        host = parsed.hostname or "127.0.0.1"
        port = str(parsed.port or 18787)
        token = str(autosend.get("token") or "")
        return host, port, token

    def _build_setup(self) -> None:
        host, port, token = self._service_endpoint()
        self.server_host = tk.StringVar(value=host)
        self.server_port = tk.StringVar(value=port)
        self.server_token = tk.StringVar(value=token)
        body = tk.Frame(self.setup, bg="#ffffff")
        body.place(relx=0.5, rely=0.38, anchor="center")
        tk.Label(body, text="Подключение к серверу", bg="#ffffff", fg=self._ink, font=(FONT_TITLE, 18)).pack(anchor="w")
        tk.Label(
            body,
            text="Адрес сервера, на котором работают службы Wolly",
            bg="#ffffff",
            fg=self._muted,
            font=(FONT_UI, 9),
            wraplength=420,
            justify="left",
        ).pack(anchor="w", pady=(8, 16))

        def field(caption: str, variable: tk.StringVar, width: int) -> tk.Entry:
            tk.Label(body, text=caption, bg="#ffffff", fg=self._muted, font=(FONT_UI, 9)).pack(anchor="w", pady=(0, 6))
            box = tk.Frame(body, bg="#ffffff", highlightthickness=1, highlightbackground=self._line, highlightcolor=self._line, bd=0)
            box.pack(anchor="w", pady=(0, 14))
            entry = tk.Entry(
                box,
                textvariable=variable,
                width=width,
                font=(FONT_UI, 10),
                bg="#ffffff",
                fg=self._ink,
                relief="flat",
                bd=0,
                highlightthickness=0,
                insertbackground=self._ink,
            )
            entry.pack(padx=8, pady=6)
            self.enable_clipboard(entry)
            return entry

        field("Адрес сервера", self.server_host, 42)
        field("Порт", self.server_port, 12)
        field("Ключ", self.server_token, 42)
        actions = tk.Frame(body, bg="#ffffff")
        actions.pack(anchor="w", pady=(4, 0))
        ttk.Button(actions, text="Проверить", command=self.check_server).pack(side="left")
        ttk.Button(actions, text="Сохранить", style="Accent.TButton", command=self.save_server).pack(side="left", padx=(8, 0))

    def _server_client(self) -> AutoSendClient:
        host = self.server_host.get().strip().replace("http://", "").replace("https://", "").strip("/")
        port = self.server_port.get().strip()
        token = self.server_token.get().strip()
        if not host:
            raise AutoSendError("Введите адрес сервера.")
        if not port.isdigit() or not (1 <= int(port) <= 65535):
            raise AutoSendError("Порт должен быть числом от 1 до 65535.")
        if not token:
            raise AutoSendError("Введите ключ.")
        return AutoSendClient(f"http://{host}:{int(port)}", token)

    def check_server(self) -> None:
        try:
            client = self._server_client()
        except AutoSendError as error:
            messagebox.showerror("Сервер", str(error))
            return

        def work() -> None:
            try:
                client.check()
            except AutoSendError as error:
                message = str(error) if "Ключ" in str(error) else "Соединение не установлено"
                self.after(0, lambda text=message: messagebox.showerror("Сервер", text))
                return
            except Exception:
                self.after(0, lambda: messagebox.showerror("Сервер", "Соединение не установлено"))
                return
            self.after(0, lambda: messagebox.showinfo("Сервер", "Связь есть, ключ подходит."))

        threading.Thread(target=work, daemon=True).start()

    def save_server(self) -> None:
        try:
            client = self._server_client()
            client.check()
        except AutoSendError as error:
            messagebox.showerror("Сервер", str(error))
            return
        services = self.config_data.setdefault("services", {})
        services["autosend"] = {"url": client.base_url, "token": client.token, "configured": True}
        save_config(self.config_data)
        self.setup.pack_forget()
        self.show_home()

    def show_setup(self) -> None:
        host, port, token = self._service_endpoint()
        self.server_host.set(host)
        self.server_port.set(port)
        self.server_token.set(token)
        self.home.pack_forget()
        self.composer.pack_forget()
        self.setup.pack(fill="both", expand=True)

    def show_home(self) -> None:
        self.composer.pack_forget()
        self.setup.pack_forget()
        self.home.pack(fill="both", expand=True)
        self.refresh_server_status()

    def refresh_server_status(self) -> None:
        autosend = (self.config_data.get("services") or {}).get("autosend") or {}
        url = str(autosend.get("url") or "").strip()
        token = str(autosend.get("token") or "").strip()

        def work() -> None:
            ok = False
            if url and token:
                try:
                    AutoSendClient(url, token).ping()
                    ok = True
                except Exception:
                    ok = False
            self.after(0, lambda: self._apply_server_status(ok))

        threading.Thread(target=work, daemon=True).start()

    def _apply_server_status(self, ok: bool) -> None:
        if ok:
            self._server_mark.configure(text="✓", fg="#1b8a3e")
            self._server_status.configure(text="Подключение к серверу установлено", fg="#1b8a3e")
            self._server_config_link.pack_forget()
        else:
            self._server_mark.configure(text="✕", fg="#d1242f")
            self._server_status.configure(text="Сервер не доступен", fg="#d1242f")
            self._server_config_link.pack(side="left", padx=(8, 0))

    def show_composer(self) -> None:
        self.home.pack_forget()
        self.setup.pack_forget()
        self.composer.pack(fill="both", expand=True)
        self.refresh_queue()
        self._composer_canvas.yview_moveto(0)

    def persist_webhook(self) -> dict:
        self.config_data["webhook_url"] = self.webhook.get().strip()
        self.config_data["timezone"] = "Europe/Moscow"
        save_config(self.config_data)
        return self.config_data

    def check_webhook(self) -> None:
        try:
            config = self.persist_webhook()
            payload = core.call_bitrix(core.webhook_url(config), "profile")
            user = payload.get("result") or {}
            name = " ".join(part for part in (user.get("NAME"), user.get("LAST_NAME")) if part).strip()
            self.who.set(f"Приятно познакомиться, {name}! Твой id в битриксе: {user.get('ID')}")
        except SystemExit as error:
            messagebox.showerror("Вебхук", str(error))
        except core.BitrixError as error:
            messagebox.showerror("Битрикс24", str(error))

    def load_channels(self) -> None:
        try:
            config = self.persist_webhook()
            url = core.webhook_url(config)
        except SystemExit as error:
            messagebox.showerror("Вебхук", str(error))
            return
        found: list[tuple[str, str]] = []
        offset = 0
        try:
            while True:
                payload = core.call_bitrix(
                    url,
                    "im.recent.list",
                    {"ONLY_CHANNEL": "Y", "SKIP_OPENLINES": "Y", "UNREAD_ONLY": "N", "OFFSET": offset, "LIMIT": 50},
                )
                result = payload.get("result") or {}
                items = result.get("items") or []
                for item in items:
                    dialog_id = str(item.get("id") or "")
                    title = str(item.get("title") or (item.get("chat") or {}).get("name") or dialog_id)
                    if dialog_id:
                        found.append((dialog_id, title))
                if not result.get("hasMore") or not items:
                    break
                offset += len(items)
        except core.BitrixError as error:
            messagebox.showerror("Каналы", str(error))
            return
        self.channels = found
        if found:
            current = self.channel_id
            chosen = next((item for item in found if item[0] == current), found[0])
            self.channel_id = chosen[0]
            self.channel.set(chosen[1])
        else:
            self.channel_id = ""
            self.channel.set("")
            messagebox.showinfo("Каналы", "Каналы не найдены. Сотрудник вебхука должен быть в канале.")
        self.refresh_queue()

    def open_channels(self) -> None:
        existing = getattr(self, "_channel_menu", None)
        if existing is not None and existing.winfo_exists():
            existing.destroy()
            return
        if not self.channels:
            return
        anchor = self._channel_anchor
        popup = tk.Toplevel(self)
        popup.overrideredirect(True)
        popup.configure(bg="#ffffff", highlightthickness=1, highlightbackground=self._line, highlightcolor=self._line)
        self._channel_menu = popup
        for dialog_id, title in self.channels:
            row = tk.Label(
                popup,
                text=title,
                anchor="w",
                bg="#ffffff",
                fg=self._ink,
                font=(FONT_UI, 10),
                padx=12,
                pady=6,
                cursor="hand2",
            )
            row.pack(fill="x")
            row.bind("<Enter>", lambda _event, item=row: item.configure(bg="#f6f7f9"))
            row.bind("<Leave>", lambda _event, item=row: item.configure(bg="#ffffff"))
            row.bind("<Button-1>", lambda _event, item_id=dialog_id, name=title: self.choose_channel(item_id, name))
        popup.update_idletasks()
        popup.geometry(
            f"{max(anchor.winfo_width(), 220)}x{popup.winfo_reqheight()}"
            f"+{anchor.winfo_rootx()}+{anchor.winfo_rooty() + anchor.winfo_height() + 4}"
        )

        def close_outside(event: tk.Event) -> None:
            if not popup.winfo_exists():
                return
            if str(event.widget).startswith(str(popup)):
                return
            popup.destroy()

        binding = self.bind_all("<Button-1>", close_outside, add="+")
        popup.bind("<Escape>", lambda _event: popup.destroy())
        popup.bind("<Destroy>", lambda _event: self.unbind_all("<Button-1>", binding), add="+")

    def choose_channel(self, dialog_id: str, title: str) -> None:
        self.channel_id = dialog_id
        self.channel.set(title)
        menu = getattr(self, "_channel_menu", None)
        if menu is not None and menu.winfo_exists():
            menu.destroy()

    def selected_channel_id(self) -> str:
        if not self.channel_id:
            raise SystemExit("Выберите канал. Сначала нажмите «Обновить».")
        return self.channel_id

    def attach_image(self) -> None:
        chosen = filedialog.askopenfilenames(
            title="Картинки",
            filetypes=[("Изображения", "*.png *.jpg *.jpeg *.gif *.webp *.bmp")],
        )
        if not chosen:
            return
        rejected: list[str] = []
        known = {path.resolve() for path in self.image_paths}
        for name in chosen:
            path = Path(name)
            if path.suffix.lower() not in IMAGE_TYPES:
                rejected.append(path.name)
                continue
            if path.stat().st_size > MAX_IMAGE_BYTES:
                rejected.append(f"{path.name} больше 20 МБ")
                continue
            if path.resolve() not in known:
                self.image_paths.append(path)
                known.add(path.resolve())
        self.refresh_image_list()
        if rejected:
            messagebox.showerror("Картинка", "Не добавлены: " + ", ".join(rejected))

    def refresh_image_list(self) -> None:
        for child in self.image_list.winfo_children():
            child.destroy()
        for index, path in enumerate(self.image_paths):
            chip = ttk.Frame(self.image_list)
            chip.pack(side="left", padx=(8, 0))
            ttk.Label(chip, text=path.name, style="Caption.TLabel").pack(side="left")
            tk.Button(
                chip,
                text=icon_close(),
                command=lambda item=index: self.remove_image(item),
                font=(icon_font(), 10),
                fg=self._muted,
                bg="#ffffff",
                activeforeground=self._muted,
                activebackground="#ffffff",
                relief="flat",
                bd=0,
                highlightthickness=0,
                cursor="hand2",
                padx=2,
                pady=0,
            ).pack(side="left")

    def remove_image(self, index: int) -> None:
        if 0 <= index < len(self.image_paths):
            del self.image_paths[index]
            self.refresh_image_list()

    def clear_image(self) -> None:
        self.image_paths.clear()
        self.refresh_image_list()

    def current_owner_id(self) -> str:
        webhook = self.webhook.get().strip()
        cached = getattr(self, "_owner_cache", None)
        if cached and cached[0] == webhook:
            return cached[1]
        config = self.persist_webhook()
        payload = core.call_bitrix(core.webhook_url(config), "profile")
        user_id = str((payload.get("result") or {}).get("ID") or "").strip()
        if not user_id:
            raise SystemExit("Битрикс24 не вернул id сотрудника.")
        self._owner_cache = (webhook, user_id)
        return user_id

    def autosend(self) -> AutoSendClient:
        settings = (self.config_data.get("services") or {}).get("autosend") or {}
        url = str(settings.get("url") or "").strip()
        token = str(settings.get("token") or "").strip()
        if not url or not token:
            raise AutoSendError("В config.json не заполнен адрес или ключ AutoSendChannel.")
        return AutoSendClient(url, token)

    def compose(self, send_at: str) -> dict:
        text = self.text.get("1.0", "end").strip()
        if not text and not self.image_paths:
            raise SystemExit("Введите текст или прикрепите картинку.")
        dialog_id = self.selected_channel_id()
        images = [
            {"name": path.name, "content_base64": base64.b64encode(path.read_bytes()).decode("ascii")}
            for path in self.image_paths
        ]
        return {
            "webhook_url": self.webhook.get().strip(),
            "channel_id": dialog_id,
            "channel_name": self.channel.get().strip(),
            "send_at": send_at,
            "text": text,
            "images": images,
        }

    def add_to_queue(self, send_at: str, notice: str) -> None:
        item = self.compose(send_at)
        self.persist_webhook()
        self.autosend().create_task(item)
        self.text.delete("1.0", "end")
        self.clear_image()
        self.refresh_queue()
        self._composer_canvas.yview_moveto(1)
        messagebox.showinfo("Очередь", notice)

    def enqueue(self) -> None:
        try:
            when = f"{self.date.get().strip()}T{self.time.get().strip()}:00"
            core.parse_send_at(when, core.timezone_of({"timezone": "Europe/Moscow"}))
            self.add_to_queue(when, "Сообщение уйдёт само в указанное время.")
        except (SystemExit, ValueError, AutoSendError) as error:
            messagebox.showerror("Очередь", str(error))

    def send_now(self) -> None:
        try:
            zone = core.timezone_of({"timezone": "Europe/Moscow"})
            when = datetime.now(zone).strftime("%Y-%m-%dT%H:%M:%S")
            self.add_to_queue(when, "Сообщение поставлено в очередь и уйдёт в ближайшую минуту.")
        except (SystemExit, ValueError, AutoSendError) as error:
            messagebox.showerror("Очередь", str(error))

    def refresh_queue(self) -> None:
        self.queue.delete(*self.queue.get_children())
        try:
            tasks = self.autosend().list_tasks(self.current_owner_id())
        except (AutoSendError, SystemExit, core.BitrixError) as error:
            self.queue.insert("", "end", iid="offline", values=("", "", "", str(error), ""))
            return
        for item in tasks:
            message_id = str(item.get("id") or "")
            preview = str(item.get("text") or "").replace("\n", " ")
            if item.get("image_count"):
                preview = (preview + f" [{item.get('image_count')} фото]").strip()
            status = str(item.get("status") or "ожидает")
            if item.get("last_error") and status != "отправлено":
                status = "ошибка"
            dialog_id = str(item.get("channel_id") or "")
            known = {channel_id: title for channel_id, title in self.channels}
            channel_name = str(item.get("channel_name") or known.get(dialog_id) or "")
            shown_when = str(item.get("send_at") or "").replace("T", " ")[:16]
            self.queue.insert("", "end", iid=message_id, values=(shown_when, channel_name, dialog_id, preview[:80], status))


def main() -> None:
    core.configure_stdio()
    App().mainloop()


if __name__ == "__main__":
    main()
