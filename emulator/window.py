"""The emulator's window: one button, one line per thing with a word or two, and a button only where it helps."""
import ctypes
import functools
import queue
import threading
import time
import tkinter as tk
from tkinter import font, messagebox

import numpy as np

from . import session
from .session import BAD, OK, WAIT, WARN

BACK, CARD, LINE, TEXT, DIM = "#121317", "#1b1d23", "#2a2d36", "#f4f5f7", "#8e95a3"
BLUE, GREY = "#3b7cff", "#2a2e38"
COLOR = {OK: "#3ecf8e", WARN: "#f5b83d", BAD: "#ff6467", WAIT: "#6ea1ff"}
ACTIONS = {"learn": "Learn", "wifi": "Restart", "clear": "Clear", "room": "Set up"}
SLOW = ("Starting", "Stopping", "Clearing", "Restarting Wi-Fi")  # nothing to look at meanwhile
WIDTH = 440
# The settings: (key, name) for a switch or a slider, and the words for session.CHOICES where there are few.
PAGES = {
    "Picture": [("resolution", "Resolution", *session.RESOLUTIONS), ("fps", "Frame rate", "72 Hz", "90 Hz"),
                ("sharp_area", "Sharp area", "Small", "Medium", "Large"), ("sharpen", "Sharpening")],
    "Encoder": [("codec", "Codec", "H.264", "HEVC", "AV1"), ("bitrate", "Bitrate, Mbit/s"), ("preset", "Preset", "Fast", "Balanced", "Quality"),
                ("multi_pass", "Two passes", "Off", "Quarter", "Full"), ("quantization", "Adaptive quality", "Off", "Spatial", "Temporal"),
                ("ten_bit", "10-bit color (HEVC)")],
    "Color": [("brightness", "Brightness, %"), ("contrast", "Contrast, %"), ("saturation", "Saturation, %"), ("gamma", "Gamma, %")],
    "Sound": [("sound", "Quest speakers"), ("sound_buffer", "Sound buffer, ms"), ("mute_pc", "Mute PC speakers"), ("microphone", "Microphone"),
              ("mic_buffer", "Mic buffer, ms")],
    "Quest": [("pause_boundary", "Pause Quest boundary"), ("protocol", "Connection", "UDP", "TCP")],
}
TITLE = "Lighthouse Headset Emulator"


@functools.lru_cache(maxsize=None)
def letters(size, weight=""):
    """Pretendard, or Windows' own font where it isn't installed. Needs the window to be there."""
    name = f"Pretendard {weight}".strip()
    if name in font.families():
        return name, size
    return "Segoe UI Semibold" if weight == "SemiBold" else "Segoe UI", size


def lighter(color, by=0.12):
    return "#" + "".join(f"{round(c + (255 - c) * by):02x}" for c in bytes.fromhex(color[1:]))


# Tk draws shapes with hard, jagged edges. These are pictures instead: each pixel gets as much of the colour as the shape
# covers of it. A shape gives the distance of every pixel from its edge, negative inside.

def rounded(x, y, w, h, r):
    def distance(px, py):
        dx, dy = np.abs(px - x - w / 2) - w / 2 + r, np.abs(py - y - h / 2) - h / 2 + r
        return np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(np.maximum(dx, dy), 0) - r
    return distance


def circle(x, y, r):
    return lambda px, py: np.hypot(px - x, py - y) - r


def ring(x, y, r, width):
    return lambda px, py: np.abs(np.hypot(px - x, py - y) - r + width / 2) - width / 2


def triangle(x, y, r):
    """Pointing up."""
    return lambda px, py: np.maximum(np.maximum((py - y), 0.866 * (px - x) - 0.5 * (py - y)), -0.866 * (px - x) - 0.5 * (py - y)) - r / 2


@functools.lru_cache(maxsize=None)  # Tk shows nothing once a picture is dropped; there are only a few hundred small ones
def picture(w, h, back, *shapes):
    """shapes: ((function, *arguments), colour), painted in this order."""
    w, h = round(w), round(h)
    py, px = np.mgrid[0:h, 0:w] + 0.5
    rgb = lambda color: np.array(list(bytes.fromhex(color[1:])), float)
    out = np.tile(rgb(back), (h, w, 1))
    for (shape, *arguments), color in shapes:
        cover = np.clip(0.5 - shape(*arguments)(px, py), 0, 1)[..., None]
        out = out * (1 - cover) + rgb(color) * cover
    return tk.PhotoImage(data=b"P6 %d %d 255\n" % (w, h) + out.round().astype(np.uint8).tobytes())


class Button(tk.Label):
    def __init__(self, parent, scale, text, command, width, height, color, size, bold=False):
        self.size = width * scale, height * scale, min(height / 2, 9) * scale
        super().__init__(parent, text=text, compound="center", bg=parent["bg"], font=letters(size, "SemiBold" if bold else "Medium"), bd=0, padx=0,
                         pady=0, cursor="hand2")
        self.command, self.color, self.enabled, self.over = command, color, True, False
        self.bind("<Enter>", lambda _: self.hover(True))
        self.bind("<Leave>", lambda _: self.hover(False))
        self.bind("<ButtonRelease-1>", lambda e: self.enabled and self.over and self.command())
        self.paint()

    def hover(self, over):
        self.over = over
        self.paint()

    def paint(self):
        w, h, r = self.size
        color = GREY if not self.enabled else lighter(self.color) if self.over else self.color
        self.configure(image=picture(w, h, self["bg"], ((rounded, 0, 0, w, h, r), color)), fg=TEXT if self.enabled else DIM)

    def set(self, text, color, enabled):
        if (text, color, enabled) != (self["text"], self.color, self.enabled):
            self.color, self.enabled = color, enabled
            self.configure(text=text, cursor="hand2" if enabled else "arrow")
            self.paint()


class Switch(tk.Frame):
    """A line of text with an on/off switch at its end; the whole line can be clicked."""

    def __init__(self, parent, scale, text, on, changed):
        super().__init__(parent, bg=parent["bg"], cursor="hand2")
        self.k, self.on, self.enabled, self.changed = scale, on, True, changed
        self.text = tk.Label(self, text=text, font=letters(12, "Medium"), bg=self["bg"], fg=TEXT)
        self.text.pack(side="left")
        self.track = tk.Label(self, bg=self["bg"], bd=0)
        self.track.pack(side="right")
        for w in (self, self.text, self.track):
            w.bind("<Button-1>", lambda _: self.click())
        self.paint()

    def click(self):
        if self.enabled:
            self.on = not self.on
            self.paint()
            self.changed(self.on)

    def enable(self, enabled):
        if enabled != self.enabled:
            self.enabled = enabled
            for w in (self, self.text, self.track):
                w.configure(cursor="hand2" if enabled else "arrow")
            self.paint()

    def paint(self):
        k, x = self.k, 29 if self.on else 11
        color = (BLUE if self.on else "#454b59") if self.enabled else ("#2b4577" if self.on else GREY)
        self.track.configure(image=picture(40 * k, 22 * k, self["bg"], ((rounded, 0, 0, 40 * k, 22 * k, 11 * k), color),
                                           ((circle, x * k, 11 * k, 8 * k), "#ffffff" if self.enabled else DIM)))
        self.text.configure(fg=TEXT if self.enabled else DIM)


class Choice(tk.Frame):
    """A row of words, one of them chosen."""
    gap = 4

    def __init__(self, parent, scale, options, chosen, changed, width):
        """options: [(value, word)]"""
        super().__init__(parent, bg=parent["bg"])
        self.k, self.width, self.changed, self.chosen = scale, width, changed, chosen
        self.words, self.off = {}, ()  # off: the values that can't be chosen now
        for value, word in options:
            w = self.words[value] = tk.Label(self, text=word, compound="center", font=letters(10, "Medium"), bg=self["bg"], bd=0, padx=0, pady=0)
            w.pack(side="left", padx=(0 if len(self.words) == 1 else self.gap * scale, 0))
            w.bind("<Button-1>", lambda _, v=value: self.pick(v))
        self.paint()

    def pick(self, value):
        if value != self.chosen and value not in self.off:
            self.chosen = value
            self.paint()
            self.changed(value)

    def set(self, chosen, off):
        if (chosen, off) != (self.chosen, self.off):
            self.chosen, self.off = chosen, off
            self.paint()

    def paint(self):
        w, h = self.width * self.k, 28 * self.k
        for value, label in self.words.items():
            on, off = value == self.chosen, value in self.off
            label.configure(image=picture(w, h, self["bg"], ((rounded, 0, 0, w, h, 8 * self.k), BLUE if on else "#20232b" if off else GREY)),
                            fg=TEXT if on else "#5b6170" if off else "#c9ced8", cursor="arrow" if on or off else "hand2")


class Tabs(Choice):
    """The same as names of pages: a line runs under all of them, a thicker blue one under the open page's."""
    gap = 0

    def __init__(self, *arguments):
        super().__init__(*arguments)
        for label in self.words.values():
            label.configure(font=letters(11, "SemiBold"), activebackground=self["bg"], activeforeground=TEXT)
            label.bind("<Enter>", lambda _, w=label: w.configure(state="active"))
            label.bind("<Leave>", lambda _, w=label: w.configure(state="normal"))

    def paint(self):
        k = self.k
        w, h = round(self.width * k), round(38 * k)
        under = ((rounded, 0, h - 1, w, 1, 0), LINE)
        for value, label in self.words.items():
            on = value == self.chosen
            label.configure(image=picture(w, h, self["bg"], under, *([((rounded, 0, h - 3 * k, w, 3 * k, 1.5 * k), BLUE)] if on else [])),
                            fg=TEXT if on else DIM, cursor="arrow" if on else "hand2")


class Slider(tk.Frame):
    """A number: dragged in steps of ten, or typed exactly."""

    def __init__(self, parent, scale, value, allowed, changed, width):
        """allowed: a range"""
        super().__init__(parent, bg=parent["bg"])
        self.k, self.value, self.allowed, self.changed, self.wide = scale, value, allowed, changed, width * scale
        k, self.saved = scale, value
        self.track = tk.Label(self, bg=self["bg"], bd=0, cursor="hand2")
        self.track.pack(side="left", padx=(0, 12 * k))
        self.track.bind("<Button-1>", self.drag)
        self.track.bind("<B1-Motion>", self.drag)
        self.track.bind("<ButtonRelease-1>", lambda _: self.save())
        box = tk.Label(self, bg=self["bg"], bd=0, image=picture(56 * k, 28 * k, self["bg"], ((rounded, 0, 0, 56 * k, 28 * k, 8 * k), GREY)))
        box.pack(side="left")
        self.text = tk.StringVar(value=str(value))
        self.entry = tk.Entry(box, textvariable=self.text, font=letters(11, "Medium"), justify="center", bd=0, highlightthickness=0, bg=GREY, fg=TEXT,
                              insertbackground=TEXT, selectbackground=BLUE, width=4, validate="key",
                              validatecommand=(self.register(lambda t: t == "" or t.isascii() and t.isdigit() and len(t) <= 3), "%P"))
        self.entry.place(relx=0.5, rely=0.5, anchor="center", width=42 * k, height=22 * k)
        self.entry.bind("<KeyRelease>", lambda _: self.typing())
        self.entry.bind("<Return>", lambda _: self.typed())
        self.entry.bind("<FocusOut>", lambda _: self.typed())
        self.paint()

    def drag(self, event):
        low, high = self.allowed[0], self.allowed[-1]
        part = min(1, max(0, (event.x - 9 * self.k) / (self.wide - 18 * self.k)))
        self.show(min(high, max(low, 10 * round((low + part * (high - low)) / 10))))

    def typed(self):
        """Takes over what stands in the box; also when the window closes with the cursor still in it."""
        self.show(min(self.allowed[-1], max(self.allowed[0], int(self.text.get() or self.saved))))
        self.save()

    def typing(self):
        if self.text.get() and int(self.text.get()) in self.allowed:  # the knob comes along
            self.value = int(self.text.get())
            self.paint()

    def save(self):
        if self.value != self.saved:
            self.saved = self.value
            self.changed(self.value)

    def show(self, value):
        self.value = value
        self.text.set(str(value))
        self.paint()

    def paint(self):
        k, w, h = self.k, self.wide, 22 * self.k
        x = 9 * k + (w - 18 * k) * (self.value - self.allowed[0]) / (self.allowed[-1] - self.allowed[0])
        self.track.configure(image=picture(w, h, self["bg"], ((rounded, 0, 9 * k, w, 4 * k, 2 * k), "#454b59"), ((rounded, 0, 9 * k, x, 4 * k, 2 * k), BLUE),
                                           ((circle, round(x, 1), 11 * k, 8 * k), "#ffffff")))


def dark_title(window):
    """The bar with the window's name, to match the rest."""
    window.update_idletasks()
    ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.windll.user32.GetParent(window.winfo_id()), 20, ctypes.byref(ctypes.c_int(1)), 4)


class Settings(tk.Toplevel):
    """In front of the main window, which can't be used until this one is closed."""

    def __init__(self, owner):
        super().__init__(owner)
        self.withdraw()  # until it is in its place
        self.owner, self.session, self.k = owner, owner.session, owner.k
        k, now = self.k, self.session.settings
        self.title("Settings")
        self.configure(bg=BACK, padx=20 * k, pady=18 * k)
        self.resizable(False, False)
        self.tabs = Tabs(self, k, [(name, name) for name in PAGES], next(iter(PAGES)), self.turn, WIDTH / len(PAGES))
        self.tabs.pack(pady=(0, 12 * k))
        high = max(map(len, PAGES.values()))  # the same for every page, so that nothing jumps
        self.card, self.pages, self.rows = tk.Frame(self, bg=CARD, width=WIDTH * k, height=(45 * high + 12) * k), {}, {}
        self.card.pack_propagate(False)
        self.card.pack()
        for page, rows in PAGES.items():
            self.pages[page] = tk.Frame(self.card, bg=CARD, padx=16 * k, pady=6 * k)
            for key, name, *words in rows:
                row, changed = self.line(self.pages[page]), lambda v, key=key: self.choose(key, v)
                if not words and key not in session.CHOICES:
                    self.rows[key] = Switch(row, k, name, now[key], changed)
                    self.rows[key].pack(fill="both", expand=True)
                    continue
                tk.Label(row, text=name, font=letters(12, "Medium"), bg=CARD, fg=TEXT).pack(side="left")
                if words:
                    self.rows[key] = Choice(row, k, list(zip(session.CHOICES[key], words)), now[key], changed, 62 if len(words) > 3 else 70)
                else:
                    self.rows[key] = Slider(row, k, now[key], session.CHOICES[key], changed, 192)
                self.rows[key].pack(side="right")
        self.turn(self.tabs.chosen)
        self.note = tk.Label(self, text="", font=letters(11), bg=BACK, fg=DIM)
        Button(self, k, "Done", self.close, WIDTH, 44, BLUE, 13, bold=True).pack(side="bottom", pady=(14 * k, 0))
        self.choose()

        self.bind("<Escape>", lambda _: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.transient(owner)
        dark_title(self)
        # From the outer edge, which geometry() wants, not rootx: Windows has an invisible border around every window.
        x = owner.winfo_x() + (owner.winfo_width() - self.winfo_reqwidth()) // 2
        y = owner.winfo_rooty() + round(24 * k)
        self.geometry(f"+{max(0, x)}+{max(0, min(y, self.winfo_screenheight() - self.winfo_reqheight() - round(80 * k)))}")
        self.deiconify()
        self.wait_visibility()
        self.grab_set()
        owner.attributes("-disabled", True)  # its title bar too
        self.focus_set()

    def close(self):
        self.typed()
        self.owner.popup = None
        self.owner.attributes("-disabled", False)  # first, or Windows brings another program to the front
        self.destroy()
        self.owner.focus_force()

    def follow(self):
        """What depends on the Quest that is connected."""
        self.rows["codec"].set(self.session.codec(), () if self.session.av1() else ("AV1",))
        self.rows["ten_bit"].enable(self.session.codec() == "Hevc")

    def typed(self):
        """Whatever stands in a box counts, also without Enter."""
        for row in self.rows.values():
            if isinstance(row, Slider):
                row.typed()

    def turn(self, page):
        self.typed()
        self.focus_set()
        for name, frame in self.pages.items():
            if name == page:
                frame.pack(fill="x")
            else:
                frame.pack_forget()

    def line(self, page):
        if page.winfo_children():
            tk.Frame(page, bg=LINE, height=1).pack(fill="x")
        row = tk.Frame(page, bg=CARD, height=44 * self.k, width=(WIDTH - 32) * self.k)
        row.pack_propagate(False)
        row.pack(fill="x")
        return row

    def choose(self, key=None, value=None):
        if key == "microphone" and value and not session.alvr.virtual_microphone():
            self.rows[key].click()  # back off
            messagebox.showinfo(TITLE, "No virtual microphone found. Steam's Remote Play installs one.", parent=self)
            return
        if key:
            self.session.set(**{key: value})
            self.owner.changed = self.owner.on
        self.follow()
        if self.owner.changed and not self.note.winfo_manager():
            self.note.config(text="Applies at the next start")
            self.note.pack(anchor="w", pady=(10 * self.k, 0))


class Window(tk.Tk):
    blocked = True

    def __init__(self):
        super().__init__()
        self.k = k = self.winfo_fpixels("1i") / 96
        self.title(TITLE)
        self.configure(bg=BACK, padx=20 * k, pady=18 * k)
        self.resizable(False, False)
        self.news, self.closing, self.on, self.shown = queue.Queue(), False, False, None
        self.session = session.Session(lambda line: None)
        if not self.session.running():  # after a crash
            threading.Thread(target=self.session.give_mic_back, daemon=True).start()

        self.top = tk.Frame(self, bg=BACK)
        self.top.pack(fill="x")
        self.page = Button(self.top, k, "Settings", self.open_settings, 84, 30, GREY, 10)
        self.page.pack(side="right")
        self.head = tk.Label(self.top, text="Checking", font=letters(20, "SemiBold"), bg=BACK, fg=TEXT, anchor="w")
        self.head.pack(side="left")
        self.note = tk.Label(self, text="", font=letters(11), bg=BACK, fg=COLOR[BAD], anchor="w", justify="left", wraplength=WIDTH * k)
        self.note.pack(fill="x", pady=(0, 10 * k))

        self.card = tk.Frame(self, bg=CARD, padx=16 * k, pady=6 * k)
        self.card.pack(fill="x")
        self.main = Button(self, k, "Start", self.start_or_stop, WIDTH, 48, BLUE, 14, bold=True)
        self.main.pack(pady=(14 * k, 0))
        self.protocol("WM_DELETE_WINDOW", self.quit_program)
        self.last, self.checked = self.session.at_first(), False
        self.show_checks(self.last)
        dark_title(self)
        threading.Thread(target=self.watch, daemon=True).start()
        self.after(50, self.tick)

    changed = False  # a setting, while SteamVR was running
    popup = None

    def open_settings(self):
        self.popup = Settings(self)

    # ------------------------------------------------ what it shows

    def empty(self):
        for w in self.card.winfo_children():
            w.destroy()

    def show_checks(self, checks):
        self.empty()
        k = self.k
        for i, (name, state, text, action) in enumerate(checks):
            if i:
                tk.Frame(self.card, bg=LINE, height=1).pack(fill="x")
            row = tk.Frame(self.card, bg=CARD, height=44 * k, width=(WIDTH - 32) * k)
            row.pack_propagate(False)
            row.pack(fill="x")
            mark = {OK: (circle, 6 * k, 6 * k, 4.5 * k), WAIT: (ring, 6 * k, 6 * k, 5 * k, 2 * k),  # not by colour alone
                    WARN: (triangle, 6 * k, 7.5 * k, 6 * k), BAD: (rounded, 1.5 * k, 1.5 * k, 9 * k, 9 * k, 2 * k)}[state]
            tk.Label(row, image=picture(12 * k, 12 * k, CARD, (mark, COLOR[state])), bg=CARD, bd=0).pack(side="left", padx=(0, 11 * k))
            tk.Label(row, text=name, font=letters(12, "Medium"), bg=CARD, fg=TEXT).pack(side="left")
            if action:
                urgent = state != OK
                Button(row, k, ACTIONS[action], lambda a=action: self.act(a), 70, 28, BLUE if urgent else GREY, 10).pack(side="right", padx=(12 * k, 0))
            tk.Label(row, text=text, font=letters(12), bg=CARD, fg=DIM if state == OK else COLOR[state]).pack(side="right")

    def show_learning(self, stage, value):
        self.empty()
        k = self.k
        tk.Label(self.card, text="Pick up the Quest" if stage == "wait" else "Rotate headset slowly in all directions", font=letters(15, "SemiBold"), bg=CARD,
                 fg=TEXT).pack(pady=(26 * k, 14 * k))
        if stage == "wait":
            tk.Label(self.card, text=str(value), font=letters(40, "SemiBold"), bg=CARD, fg=COLOR[WAIT]).pack(pady=(0, 18 * k))
        else:
            wide = (WIDTH - 72) * k
            high = 10 * k
            bar = tk.Label(self.card, bg=CARD, bd=0, image=picture(wide, high, CARD, ((rounded, 0, 0, wide, high, high / 2), LINE),
                                                                   ((rounded, 0, 0, max(wide * value, high), high, high / 2), COLOR[OK])))
            bar.pack(pady=(24 * k, 40 * k))

    def tick(self):
        checks = None
        while not self.news.empty():
            self.on, checks = self.news.get()
            self.checked = True
            self.blocked = any(s == BAD for _, s, _, _ in checks)
        if self.popup:
            self.popup.follow()
        busy, learning = self.session.busy, self.session.learning
        if learning:
            now = ("learn", learning[0], round(learning[1], 2))
            if now != self.shown:
                self.show_learning(*learning)
                self.shown = now
        elif checks is not None or (self.shown and self.shown[0] == "learn"):
            self.last = checks if checks is not None else self.last
            if self.shown != ("checks", *self.last):
                self.show_checks(self.last)
                self.shown = ("checks", *self.last)
        if not self.on:
            self.changed = False
        self.head.config(text=busy or ("Running" if self.on else "Checking" if not self.checked else "Not ready" if self.blocked else "Ready"))
        self.page.set("Settings", GREY, not busy)
        if self.session.error:
            self.note.config(text=self.session.error[:90], fg=COLOR[BAD])
        else:
            self.note.config(text="Applies at the next start" if self.changed else "", fg=DIM)
        if learning:
            self.main.set("Cancel", GREY, True)
        else:
            self.main.set("Stop" if self.on else "Start", GREY if self.on else BLUE, not busy and (self.on or not self.blocked))
        if self.closing and not busy:
            self.destroy()
            return
        self.after(100, self.tick)

    # ------------------------------------------------ what it does

    def start_or_stop(self):
        if self.session.learning:
            self.session.cancel.set()
        elif self.on:
            self.session.do("Stopping", self.session.stop)
        else:
            self.session.do("Starting", self.session.start)

    def act(self, action):
        if self.session.busy:
            return
        if action == "clear":
            if messagebox.askokcancel(self.title(), "Clear your room?" + (" SteamVR will restart." if self.on else "")):
                self.session.do("Clearing", self.session.clear_room)
        elif action == "learn":
            self.session.do("Learning", self.session.learn)
        elif action == "wifi":
            self.session.do("Restarting Wi-Fi", self.session.restart_wifi)
        else:
            self.session.do("Opening Room Setup", self.session.room_setup)

    def watch(self):
        """Looks at everything every few seconds, away from the window."""
        while not self.closing:
            if self.session.busy in SLOW or self.session.learning:
                time.sleep(0.3)
                continue
            try:
                self.news.put((self.session.running(), self.session.checks()))
            except (Exception, SystemExit) as e:  # something went away while it was being asked
                self.session.say(f"checking failed: {e}")
            for _ in range(8):  # sooner when something has just finished
                busy = self.session.busy
                time.sleep(0.4)
                if busy and not self.session.busy:
                    break

    def quit_program(self):
        if self.session.learning:
            self.session.cancel.set()
        elif self.session.busy:
            return
        elif self.on:
            if messagebox.askokcancel(self.title(), "Stop SteamVR and close?"):
                self.closing = True
                self.session.do("Stopping", self.session.stop)
        else:
            self.closing = True


def main():
    kernel, user = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    only = kernel.CreateMutexW(None, False, "LighthouseHeadsetEmulator")  # held until the program ends
    if ctypes.get_last_error() == 183:  # it is open already: show that one
        there = user.FindWindowW(None, TITLE)
        user.ShowWindow(there, 9)
        user.SetForegroundWindow(there)
        return
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # or Windows blurs it
    session.quiet_children()
    Window().mainloop()
    kernel.CloseHandle(only)

