"""Everything the emulator does, without its window: starting and stopping, and what state things are in.

SteamVR runs on a profile of its own (data/) that starts out like a new PC with a new Lighthouse headset: it has no
room, so SteamVR opens its Room Setup, and the room made there stays for the next time.
"""
import asyncio
import contextlib
import glob
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import wave
import winsound

import numpy as np

from . import alvr, alvr_stats, motion, quest, steamvr
from .alvr import NOBODY

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = steamvr.DATA
SETTINGS = os.path.join(DATA, "emulator.json")
# Named like Virtual Desktop's, and about as large (pixels across, for each eye).
RESOLUTIONS = {"Low": 1728, "Medium": 2016, "High": 2496, "Ultra": 2688}
COLORS = ("brightness", "contrast", "saturation", "gamma")  # %, 100 leaves the picture as it is
# bitrate: Mbit/s; buffers: ms
CHOICES = {"resolution": list(RESOLUTIONS), "fps": [72, 90], "codec": ["H264", "Hevc", "AV1"], "bitrate": range(10, 501),
           "sharp_area": list(alvr.SHARP_AREAS), "preset": list(alvr.NVENC_PRESETS), "multi_pass": ["Disabled", "QuarterResolution", "FullResolution"],
           "quantization": ["Disabled", "Spatial", "Temporal"], "brightness": range(50, 151), "contrast": range(50, 151), "saturation": range(0, 201),
           "gamma": range(50, 201), "sound_buffer": range(20, 201), "mic_buffer": range(20, 201), "protocol": ["Udp", "Tcp"]}
DEFAULTS = {"quest": "", "resolution": "Ultra", "fps": 90, "codec": "H264", "bitrate": 150, "sharpen": True, "microphone": False,
            "mute_pc": False, "pause_boundary": True, "sharp_area": "Medium", "preset": "Speed", "multi_pass": "QuarterResolution",
            "quantization": "Spatial", "ten_bit": False, **dict.fromkeys(COLORS, 100), "sound": True, "sound_buffer": 50, "mic_buffer": 50,
            "protocol": "Udp"}
AV1_QUESTS = ("eureka", "panther")  # Quest 3 and 3S, by the names ALVR knows them by too; the others can't decode it
QUEST_PORT = 28443  # where the patched ALVR sends the Quest's own position, for learn()
OK, WARN, BAD, WAIT = "ok", "warn", "bad", "wait"
ROOM_SETUP = os.path.join("tools", "steamvr_room_setup", "win64", "steamvr_room_setup.exe")


def quiet_children():
    """A windowed program would flash a console for every tool it runs."""
    old = subprocess.Popen.__init__

    def init(self, *a, **k):
        if not k.get("creationflags"):
            k["creationflags"] = subprocess.CREATE_NO_WINDOW
        old(self, *a, **k)
    subprocess.Popen.__init__ = init


# ---------------------------------------------------------------- plain questions

def recording(config):
    """Does Steam record games in the background? It takes the video encoder away from ALVR. config: localconfig.vdf"""
    block = re.search(r'"GameRecording"\s*\{(.*)', config, re.S)
    mode = block and re.search(r'"BackgroundRecordMode"\s*"(\d+)"', block[1])
    return bool(mode) and mode[1] == "1"


def steam_records():
    files = glob.glob(os.path.join(steamvr.steam_root(), "userdata", "*", "config", "localconfig.vdf"))
    if not files:
        return False
    with open(max(files, key=os.path.getmtime), encoding="utf-8", errors="replace") as f:
        return recording(f.read())


def quests(listing):
    """[(serial, state, device)] of the Quests in `adb devices -l`, those on the network first. Ones that haven't allowed
    this PC yet don't say what they are. device: "seacliff" for a Quest Pro, see AV1_QUESTS."""
    found = []
    for line in listing.splitlines()[1:]:
        m = re.match(r"(\S+)\s+(device|unauthorized|offline)\b(.*)", line)
        if m and (m[2] != "device" or "model:quest" in m[3].lower()):
            device = re.search(r"\bdevice:(\S+)", m[3])
            found.append((m[1], m[2], device[1] if device else ""))
    return sorted(found, key=lambda x: (x[1] != "device", ":" not in x[0]))


def room_universe(rooms, last=None):
    """The base stations' universe a room was made in, from chaperone_info.vrchap; `last`: the one they were last in."""
    ids = [int(u["universeID"]) for u in rooms.get("universes", [])]
    return last if last in ids else ids[-1] if ids else None


def quest_position(packet):
    """[time, serial, valid, result, connected, x, y, z, qw, qx, qy, qz] of the headset in one of the packets the
    patched ALVR sends (native/protocol.h), or None. Its times are on the clock steamvr_client uses."""
    if len(packet) != 245 or packet[:4] != b'TPS1':
        return None
    t, = struct.unpack_from("<Q", packet, 8)
    flags, x, y, z, qx, qy, qz, qw = struct.unpack_from("<B7f", packet, 16)
    return [t / 1e9, "Quest", bool(flags & 1), 200, True, x, y, z, qw, qx, qy, qz]


def progress(tracker, seconds, least):
    """0 to 1: how much of the time and of the tilting that learning needs is done."""
    if len(tracker) < 300:
        return 0.0
    turned = motion.axes_turned([[r[0], *r[5:]] for r in tracker[::10]])[1]
    return float(min(1, seconds / least, turned / 13))


def chime():
    """A soft one: two quiet notes that fade away."""
    t = np.arange(int(0.9 * 44100)) / 44100
    note = lambda hz, start: np.where(t > start, np.sin(2 * np.pi * hz * t) * np.exp(-6 * (t - start)) * np.minimum(1, (t - start) / 0.01), 0)
    sound = (0.09 * 32767 * (note(523.25, 0) + note(783.99, 0.12))).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(sound.tobytes())
    winsound.PlaySound(out.getvalue(), winsound.SND_MEMORY)


def default_mic(change=None):
    """Windows' default recording devices, one id for each of its three uses; or sets them."""
    out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "default_mic.ps1"),
                          *(["-Set", "|".join(change)] if change else [])], capture_output=True, text=True, timeout=30).stdout.strip()
    return out.split("|") if out.count("|") == 2 else None


def mics_back(before, during, now):
    """What to set after a session: SteamVR leaves its microphone (`during`) as Windows' default. A use that the user
    gave to another device meanwhile stays so."""
    return [b if n == d else n for b, d, n in zip(before, during, now)]


# ---------------------------------------------------------------- the session

class Log(io.TextIOBase):
    """Takes what the tools print."""

    def __init__(self, say):
        self.say, self.rest = say, ""

    def write(self, text):
        *lines, self.rest = (self.rest + text).split("\n")
        for line in lines:
            if line.strip():
                self.say(line.strip())
        return len(text)


class Session:
    def __init__(self, say=None):
        os.makedirs(DATA, exist_ok=True)
        out = sys.stdout  # print would come back here while an action runs, see do()
        say = say or (lambda line: out and out.write(line + "\n") and out.flush())
        self._say, self.busy, self.error = say, None, None
        self.device = ""  # which Quest is connected, see quests()
        self.learning, self.cancel = None, threading.Event()  # ("wait", seconds left) or ("tilt", part done)
        self.settings = dict(DEFAULTS)
        with contextlib.suppress(OSError, ValueError), open(SETTINGS, encoding="utf-8") as f:
            self.settings.update({k: v for k, v in json.load(f).items() if k in DEFAULTS and v in CHOICES.get(k, [v])})

    def say(self, line):
        with contextlib.suppress(OSError), open(os.path.join(DATA, "emulator.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
        self._say(line)

    def set(self, **changes):
        self.settings.update(changes)
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(self.settings, f, indent=1)

    def av1(self):
        return self.device in AV1_QUESTS

    def codec(self):
        """The one chosen, or H.264 while the Quest that is connected can't do AV1."""
        return "H264" if self.settings["codec"] == "AV1" and not self.av1() else self.settings["codec"]

    def options(self):
        """The settings as alvr.py wants them."""
        s = self.settings
        same = ("fps", "sharpen", "mute_pc", "sharp_area", "preset", "multi_pass", "quantization", "sound", "sound_buffer", "mic_buffer", "protocol")
        return {**{k: s[k] for k in same}, "width": RESOLUTIONS[s["resolution"]], "codec": self.codec(), "mbps": s["bitrate"], "color": tuple(s[k] / 100 for k in COLORS),
                "ten_bit": s["ten_bit"] and self.codec() == "Hevc",  # the Quest can't decode H.264 with 10
                "microphone": alvr.virtual_microphone() if s["microphone"] else None}

    def do(self, name, action, done=lambda: None):
        """Runs one thing at a time, away from the window. The tools give up with sys.exit("why")."""
        if self.busy:
            return False
        self.busy, self.error = name, None

        def work():
            try:
                with contextlib.redirect_stdout(Log(self.say)):
                    action()
            except SystemExit as e:
                self.error = str(e.code) if e.code not in (None, 0) else None
            except subprocess.TimeoutExpired:
                self.error = "The Quest doesn't answer"
            except Exception as e:  # the window has to survive it
                self.error = f"{type(e).__name__}: {e}"
            finally:
                if self.error:
                    self.say("! " + self.error)
                self.busy = None
                done()
        threading.Thread(target=work, daemon=True).start()
        return True

    # ------------------------------------------------ the Quest

    def find_quest(self):
        """Its serial once this PC may use it, else raises with what to do. Moves it from USB to the network."""
        def listing():
            try:
                return quests(subprocess.run(["adb", "devices", "-l"], capture_output=True, text=True, timeout=15).stdout)
            except FileNotFoundError:
                raise RuntimeError("adb missing")
        found = listing()
        if not any(s == "device" for _, s, _ in found) and quest.there(self.settings["quest"]):
            with contextlib.suppress(subprocess.TimeoutExpired):
                subprocess.run(["adb", "connect", self.settings["quest"]], capture_output=True, timeout=5)
            found = listing()
        ready = [(s, device) for s, state, device in found if state == "device"]
        self.device = ready[0][1] if ready else ""
        if not ready:
            raise RuntimeError("Allow this PC" if found else "Connect in ADB")
        serial = ready[0][0]
        if ":" not in serial:
            address = subprocess.run(["adb", "-s", serial, "shell", "ip -f inet addr show wlan0"], capture_output=True, text=True).stdout
            ip = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", address)
            if not ip:
                raise RuntimeError("Wi-Fi off")
            subprocess.run(["adb", "-s", serial, "tcpip", "5555"], capture_output=True, timeout=15)
            time.sleep(2)
            serial = ip[1] + ":5555"
            subprocess.run(["adb", "connect", serial], capture_output=True, timeout=15)
        os.environ["QUEST_SERIAL"] = serial
        if serial != self.settings["quest"]:
            self.set(quest=serial)
        return serial

    def restart_wifi(self):
        self.find_quest()
        quest.adb("shell", "setsid nohup sh -c 'sleep 1; svc wifi disable; sleep 4; svc wifi enable' < /dev/null > /dev/null 2>&1 &")
        self.say("the Quest's Wi-Fi is restarting")
        time.sleep(9)
        for _ in range(15):
            with contextlib.suppress(subprocess.TimeoutExpired):
                subprocess.run(["adb", "disconnect", self.settings["quest"]], capture_output=True, timeout=5)
                subprocess.run(["adb", "connect", self.settings["quest"]], capture_output=True, timeout=5)
                if quest.adb("shell", "echo here", check=False, timeout=5) == "here":
                    self.say("the Quest is back")
                    return
            time.sleep(2)
        sys.exit("the Quest didn't come back: check its Wi-Fi")

    # ------------------------------------------------ running

    def running(self):
        return steamvr.ours()

    def start(self):
        try:
            self.find_quest()
        except RuntimeError as e:
            sys.exit(f"Quest: {e}")
        if not os.path.exists(steamvr.OVERRIDE):
            alvr.write_override(tracker=NOBODY)
        # With it SteamVR knows from the first moment that there is a room; without a room it must ask for one.
        alvr.write_override(port=QUEST_PORT, universe=self.universe() or 0)
        if not os.path.exists(alvr.SESSION):
            alvr.first()
        self.say("starting SteamVR and the Quest app")
        if self.settings["pause_boundary"]:
            quest.adb("shell", "setprop debug.oculus.guardian_pause 1")
        options = self.options()
        if options["microphone"]:
            self.keep_mic()
        alvr.start(**options)
        if options["microphone"]:
            time.sleep(1)
            self.keep_mic(during=True)
        self.clear_the_way()
        self.say("running")

    @staticmethod
    def universe():
        def load(*path):
            with contextlib.suppress(OSError, ValueError), open(os.path.join(DATA, *path), encoding="utf-8") as f:
                return json.load(f)
            return {}
        return room_universe(load("config", "chaperone_info.vrchap"), load("lh", "lastroom.json").get("universe"))

    def clear_the_way(self):
        """SteamVR opens its dashboard when a headset connects. Until it is closed no program gets input, and Room Setup
        says that everything is off."""
        for _ in range(10):
            room = steamvr.client("roominfo")
            if room.get("state") == 1:
                return
            if room.get("dashboard"):
                steamvr.vrcmd("--hidedashboard")
                self.say("closed SteamVR's dashboard, for Room Setup")
                return
            time.sleep(0.5)

    def keep_mic(self, during=False):
        """Notes Windows' default microphones: before SteamVR changes them, and then what it made of them."""
        path = os.path.join(DATA, "microphones.json")
        kept = {}
        with contextlib.suppress(OSError, ValueError), open(path, encoding="utf-8") as f:
            kept = json.load(f)
        if "before" in kept and not during:  # from a session that never stopped properly: that is the real one
            return
        now = default_mic()
        if now:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({**kept, "during" if during else "before": now}, f)

    def give_mic_back(self):
        path = os.path.join(DATA, "microphones.json")
        with contextlib.suppress(OSError, ValueError):
            with open(path, encoding="utf-8") as f:
                kept = json.load(f)
            now = default_mic()
            if now and "during" in kept:
                back = mics_back(kept["before"], kept["during"], now)
                if back != now and default_mic(back) != back:
                    self.say("! couldn't set the default microphone back")
                    return
            os.remove(path)

    def stop(self):
        steamvr.stop()
        self.give_mic_back()
        with contextlib.suppress(RuntimeError, subprocess.TimeoutExpired):  # asleep already
            self.find_quest()
            quest.adb("shell", "setprop debug.oculus.guardian_pause 0", check=False)  # also if it was switched off meanwhile
            quest.release(alvr.PKG)
        self.say("stopped: your normal SteamVR is as it was")

    def room_setup(self):
        """SteamVR opens it by itself while there is no room; this is for making another one."""
        exe = os.path.join(steamvr.steamvr_root(), ROOM_SETUP)
        subprocess.Popen([exe], env=steamvr.environment(), cwd=os.path.dirname(exe), creationflags=subprocess.DETACHED_PROCESS,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def clear_room(self):
        """Back to a new headset without a room. The last one is kept beside it, as chaperone_info.last.vrchap."""
        path = os.path.join(DATA, "config", "chaperone_info.vrchap")
        if not os.path.exists(path):
            sys.exit("there is no room to clear")
        kept = path.replace(".vrchap", ".last.vrchap")
        on = self.running()  # SteamVR holds on to the room it has: it has to start again
        if on:
            steamvr.stop()
        os.replace(path, kept)
        self.say("room cleared" if on else "room cleared: SteamVR asks for a new one at the next start")
        if on:
            self.start()

    def pick_tracker(self, on):
        """The tracker the headset follows, of those that are on; the last one if it is among them."""
        now = alvr.read_override().get("tracker", [NOBODY])[0]
        if now in on or not on:
            return now
        values = {k: v for k, v in alvr.read_override().items() if k != "mount"}  # it was another tracker's
        with contextlib.suppress(OSError):
            os.remove(steamvr.OVERRIDE)
        alvr.write_override(**{**values, "tracker": on[0]})
        self.say(f"the headset follows {on[0]}")
        return on[0]

    def learn(self, grace=5, least=10, most=60):
        """How the tracker sits on the Quest: from both, tilted together by hand. self.learning says how it goes."""
        on = steamvr.trackers()
        if not on:
            sys.exit("Turn on the tracker")
        serial = self.pick_tracker(on)
        self.cancel.clear()
        try:
            end = time.time() + grace
            while time.time() < end:
                self.learning = ("wait", int(np.ceil(end - time.time())))
                if self.cancel.wait(0.1):
                    return
            self.learning = ("tilt", 0.0)
            tracker, own = self.record(serial, least, most)
            if self.cancel.is_set():
                return
            if tracker is None:
                sys.exit("Not tilted enough")
            self.learning = ("tilt", 1.0)
            late, _ = motion.find_delay(tracker, own)  # a few ms between the two recordings
            own = [[r[0] - late, *r[1:]] for r in own]
            b = motion.at([r[0] for r in tracker if own[0][0] < r[0] < own[-1][0]], own)
            if not alvr.learned(serial, tracker, b):
                sys.exit("Didn't fit: is the tracker firm?")
            chime()
            self.say("tracker position learned")
        finally:
            self.learning = None

    def record(self, serial, least, most):
        """Rows of the tracker, and of the Quest as it sees itself, until they were tilted enough; (None, None) if not."""
        tracker, own, stop = [], [], threading.Event()
        client = subprocess.Popen([steamvr.CLIENT, "log", "lighthouse", str(most + 5)], env=steamvr.environment(), stdout=subprocess.PIPE, text=True)

        def follow_tracker():
            for line in client.stdout:
                with contextlib.suppress(ValueError):
                    r = json.loads(line)
                    if r[1] == serial and r[2] and r[3] == 200:
                        tracker.append(r)

        def follow_quest():
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.bind(("127.0.0.1", QUEST_PORT))
                s.settimeout(0.3)
                while not stop.is_set():
                    with contextlib.suppress(socket.timeout, ConnectionResetError):
                        row = quest_position(s.recv(512))
                        if row:
                            own.append(row)
        threads = [threading.Thread(target=f, daemon=True) for f in (follow_tracker, follow_quest)]
        for t in threads:
            t.start()
        try:
            begin = time.time()
            while time.time() < begin + most and not self.cancel.wait(0.25):
                part = progress(tracker, time.time() - begin, least)
                self.learning = ("tilt", part)
                if part >= 1 and len(own) > 500:
                    return list(tracker), list(own)
            return None, None
        finally:
            stop.set()
            client.kill()
            for t in threads:
                t.join(2)

    # ------------------------------------------------ what state things are in

    def checks(self):
        """[(name, state, a word or two, what can be done: None, "learn", "wifi", "clear" or "room")]"""
        if not steamvr.built():
            return [("Emulator", BAD, "Run build.py", None)]
        on = self.running()
        out = []
        try:
            self.find_quest()
            level = re.search(r"level: (\d+)", quest.adb("shell", "dumpsys battery", check=False))
            out.append(("Quest", OK, f"{level[1]} %" if level else "Connected", None))
            now, best = alvr.link_speed(quest.adb("shell", "cmd wifi status", check=False))
            slow = alvr.link_slow(now, best)
            out.append(("Wi-Fi", WARN if slow else OK, ("Slow, " if slow else "") + f"{now} Mbit/s" if now else "On", "wifi" if slow else None))
        except RuntimeError as e:
            out.append(("Quest", BAD, str(e), None))
        except subprocess.TimeoutExpired:
            self.device = ""
            out = [("Quest", BAD, "Connect in ADB", None)]
        if steam_records():
            out.append(("Steam recording", WARN, "Turn it off", None))
        if on:
            return out + self.live()
        if steamvr.running("vrserver.exe", "vrmonitor.exe"):
            out.append(("SteamVR", BAD, "Close it first", None))
        out.append(self.saved_room())
        return out

    def at_first(self):
        """What to show until checks() is through."""
        return [("Quest", WAIT, "Looking", None), self.saved_room()]

    @staticmethod
    def saved_room():
        made = Session.universe() is not None
        return "Room", OK, "Saved" if made else "New", "clear" if made else None

    def live(self):
        devices, rows = steamvr.client("devices", lines=True), steamvr.client("log", "lighthouse", "0.3", lines=True)
        room = steamvr.client("roominfo")
        if not isinstance(devices, list) or not isinstance(rows, list):
            return [("SteamVR", WAIT, "Starting", None)]
        seen = {r[1] for r in rows if r[2] and r[3] == 200}
        on = [d["serial"] for d in devices if d["class"] == 3 and d["connected"] and d["system"] == "lighthouse"]
        tracker = self.pick_tracker(on)
        out = [self.stream()]
        if not on:
            out.append(("Tracker", BAD, "Turn it on", None))
        elif tracker not in seen:
            out.append(("Tracker", WARN, "Out of sight", None))
        elif "mount" not in alvr.read_override():
            out.append(("Tracker", BAD, "Not learned", "learn"))
        else:
            out.append(("Tracker", OK, "Ready", "learn"))
        if room.get("state") == 1:
            out.append(("Room", OK, f"{room['width']:.1f} × {room['depth']:.1f} m" if room["width"] else "Standing", "clear"))
        elif room.get("dashboard"):
            out.append(("Room", WARN, "Close dashboard", None))
        elif steamvr.running("steamvr_room_setup.exe"):
            out.append(("Room", WAIT, "Setting up", None))
        else:
            out.append(("Room", WARN, "None", "room"))
        return out

    def stream(self):
        try:
            frames, _ = asyncio.run(alvr_stats.collect(1))
        except Exception:  # ALVR's page isn't up yet, or is going away
            frames = []
        if len(frames) < 20:
            return "Video", WAIT, "Waiting", None
        ms = 1000 * float(np.median([f["total_pipeline_latency_s"] for f in frames]))
        return "Video", OK if ms < 90 else WARN, f"{ms:.0f} ms", None
