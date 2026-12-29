"""SteamVR on a profile of its own (data/): its settings, logs and driver list are separate and each start works on fresh
copies of the Lighthouse data, so the normal SteamVR setup is not changed. SteamVR can only run once.
"""
import ctypes
import ctypes.wintypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import winreg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
EXTERNAL = os.path.join(ROOT, "external")  # what build.py fetches
ALVR = os.path.join(EXTERNAL, "alvr")
CLIENT = os.path.join(ROOT, "build", "steamvr_client.exe")
OVERRIDE = os.path.join(DATA, "alvr_override.txt")  # alvr.py writes it, the patched ALVR reads it
STARTED = os.path.join(DATA, "started.json")  # the SteamVR started here


def steam_root():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
        return os.path.normpath(winreg.QueryValueEx(k, "SteamPath")[0])


def steamvr_root():
    path = os.path.join(os.environ["LOCALAPPDATA"], "openvr", "openvrpaths.vrpath")
    with open(path, encoding="utf-8") as f:
        for r in json.load(f)["runtime"]:
            if os.path.exists(os.path.join(r, "bin", "win64", "vrmonitor.exe")):
                return r
    sys.exit("SteamVR is not installed")


def running(*names):
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace").stdout
    return {n for n in names if f'"{n}"'.lower() in out.lower()}


def windows(exe):
    """[(handle, title)] of the visible top-level windows of the processes named exe."""
    user, kernel, found = ctypes.windll.user32, ctypes.windll.kernel32, []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def each(h, _):
        pid = ctypes.wintypes.DWORD()
        user.GetWindowThreadProcessId(h, ctypes.byref(pid))
        p = kernel.OpenProcess(0x1000, False, pid.value) if user.IsWindowVisible(h) else None
        if p:
            path, n = ctypes.create_unicode_buffer(1024), ctypes.wintypes.DWORD(1024)
            if kernel.QueryFullProcessImageNameW(p, 0, path, ctypes.byref(n)) and path.value.lower().endswith("\\" + exe):
                title = ctypes.create_unicode_buffer(256)
                user.GetWindowTextW(h, title, 256)
                found.append((h, title.value))
            kernel.CloseHandle(p)
        return True
    user.EnumWindows(each, 0)
    return found


def wait_closed(seconds):
    for _ in range(int(seconds * 2)):
        if not running("vrserver.exe", "vrmonitor.exe"):
            return True
        time.sleep(0.5)
    return False


def built():
    return os.path.exists(CLIENT) and os.path.exists(os.path.join(ALVR, "bin", "win64", "driver_alvr_server.dll"))


# ---------------------------------------------------------------- the profile

def merge(into, values):
    for k, v in values.items():
        if isinstance(v, dict):
            merge(into.setdefault(k, {}), v)
        else:
            into[k] = v


def make_profile():
    """Returns the environment SteamVR has to be started with. No room is put in: without one SteamVR opens Room Setup."""
    steam, vr = steam_root(), steamvr_root()
    config, logs, lh = (os.path.join(DATA, n) for n in ("config", "logs", "lh"))
    for d in (config, logs, lh):
        os.makedirs(d, exist_ok=True)
    # The base stations' calibration, copied anew each time: the normal setup stays the original.
    real = os.path.join(steam, "config", "lighthouse")
    if os.path.isdir(real):
        shutil.copytree(real, os.path.join(config, "lighthouse"), dirs_exist_ok=True)
    for name in ("roommap.json", "hostframe.json", "lastroom.json"):  # openhouse's, a different Lighthouse driver
        src = os.path.join(os.environ["APPDATA"], "lh", name)
        if os.path.exists(src):
            shutil.copy2(src, lh)

    path = os.path.join(config, "steamvr.vrsettings")
    settings = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            settings = json.load(f)
    merge(settings, {
        "steamvr": {"activateMultipleDrivers": True, "forcedDriver": "alvr_server", "enableHomeApp": False, "showMirrorView": True,
                    # The picture is already larger than the display; SteamVR would add half as much again.
                    "supersampleManualOverride": True, "supersampleScale": 1.0},
        "power": {"turnOffScreensTimeout": 86400.0, "turnOffControllersTimeout": 0.0, "pauseCompositorOnStandby": False,
                  "powerOffOnExit": False},  # or every restart means switching the trackers on again
        # Other headsets' drivers have no business here.
        "driver_oculus": {"enable": False}, "driver_oculus_legacy": {"enable": False}, "driver_vrlink": {"enable": False},
    })
    with open(path, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=3)
    paths = os.path.join(DATA, "openvrpaths.vrpath")
    with open(paths, "w", encoding="utf-8") as f:
        json.dump({"config": [config], "external_drivers": [ALVR], "jsonid": "vrpathreg", "log": [logs], "runtime": [vr], "version": 1}, f, indent=1)
    return dict(environment(), ALVR_TRACKING_OVERRIDE=OVERRIDE,
                # openhouse finds these on its own, and would otherwise use the normal setup's. The stock driver ignores them.
                LH_STEAM_CONFIG_DIR=os.path.join(config, "lighthouse"), LH_ROOM_MAP=os.path.join(lh, "roommap.json"),
                LH_CHAPERONE=os.path.join(config, "chaperone_info.vrchap"), LH_NO_AUTO_RADIO_UPDATE="1")


def environment():
    """For programs that are to use the SteamVR of this profile."""
    return dict(os.environ, VR_PATHREG_OVERRIDE=os.path.join(DATA, "openvrpaths.vrpath"), VR_CONFIG_PATH=os.path.join(DATA, "config"),
                VR_LOG_PATH=os.path.join(DATA, "logs"), OPENVR_API_DLL=os.path.join(steamvr_root(), "bin", "win64", "openvr_api.dll"))


def fingerprint():
    """Hashes of the normal setup's files, to prove a run left them alone."""
    steam = steam_root()
    files = [os.path.join(os.environ["LOCALAPPDATA"], "openvr", "openvrpaths.vrpath"), os.path.join(steam, "config", "chaperone_info.vrchap"),
             os.path.join(steam, "config", "steamvr.vrsettings"), os.path.join(steam, "config", "lighthouse", "lighthousedb.json")]
    files += [os.path.join(os.environ["APPDATA"], "lh", n) for n in ("roommap.json", "hostframe.json", "lastroom.json")]
    out = {}
    for p in files:
        if os.path.exists(p):
            with open(p, "rb") as f:
                out[p] = hashlib.sha256(f.read()).hexdigest()
    return out


# ---------------------------------------------------------------- talking to it

def client(*args, lines=False):
    r = subprocess.run([CLIENT, *args], env=environment(), capture_output=True, text=True)
    try:
        if lines:
            return [json.loads(x) for x in r.stdout.splitlines()]
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": f"client failed ({r.returncode}): {r.stdout}{r.stderr}"}


def vrcmd(*args):
    subprocess.run([os.path.join(steamvr_root(), "bin", "win64", "vrcmd.exe"), *args], env=environment(), capture_output=True, timeout=10)


def trackers():
    """Serials of the Lighthouse trackers that are on."""
    return [d["serial"] for d in client("devices", lines=True) if d["class"] == 3 and d["connected"] and d["system"] == "lighthouse"]


def ours():
    """Is the running SteamVR the one started here?"""
    try:
        with open(STARTED, encoding="utf-8") as f:
            pid = json.load(f)["pid"]
    except (OSError, ValueError):
        return False
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace").stdout
    return "vrmonitor.exe" in out.lower()


# ---------------------------------------------------------------- running it

def start():
    busy = running("vrserver.exe", "vrmonitor.exe", "vrcompositor.exe")
    if busy:
        sys.exit("SteamVR is already running: close it first")
    env = make_profile()
    with open(os.path.join(DATA, "before.json"), "w") as f:
        json.dump(fingerprint(), f)
    exe = os.path.join(steamvr_root(), "bin", "win64", "vrmonitor.exe")
    p = subprocess.Popen([exe], env=env, cwd=os.path.dirname(exe), creationflags=subprocess.DETACHED_PROCESS,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(STARTED, "w", encoding="utf-8") as f:
        json.dump({"pid": p.pid}, f)
    for _ in range(60):
        time.sleep(0.5)
        if running("vrserver.exe") and isinstance(client("devices", lines=True), list):
            time.sleep(4)
            return
    sys.exit("SteamVR didn't start")


def stop():
    if not running("vrserver.exe", "vrmonitor.exe"):
        print("SteamVR isn't running")
    elif not ours():
        sys.exit("SteamVR wasn't started here: not touching it")
    else:
        for h, title in windows("vrmonitor.exe"):
            if title.startswith("SteamVR"):  # its status window: closing that quits SteamVR
                ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)
        if not wait_closed(12):
            print("it ignored the request to close: ending it")  # only ours can be running, and it works on copies
            for exe in ("steamvr_room_setup.exe", "vrmonitor.exe", "vrserver.exe"):
                subprocess.run(["taskkill", "/F", "/T", "/IM", exe], capture_output=True)
            if not wait_closed(8):
                sys.exit("SteamVR doesn't close")
    before = os.path.join(DATA, "before.json")
    if os.path.exists(before):
        with open(before) as f:
            old = json.load(f)
        changed = [p for p, h in fingerprint().items() if old.get(p) != h]
        print("normal SteamVR setup: " + ("untouched" if not changed else "CHANGED since start: " + ", ".join(changed)))
