"""The Quest, through adb."""
import os
import socket
import subprocess

DEVICE_DIR = "/data/local/tmp/lighthouse-emulator"
KEEP_AWAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "keep_awake.sh")


def there(address):
    """Does anything answer at this ip:port? adb itself waits 20 s for a Quest that is asleep."""
    host, _, port = address.rpartition(":")
    try:
        socket.create_connection((host, int(port)), timeout=1).close()
        return True
    except (OSError, ValueError):
        return False


def adb(*args, check=True, timeout=15):
    """What it prints. Raises subprocess.TimeoutExpired when the Quest went to sleep meanwhile."""
    cmd = ["adb"] + (["-s", os.environ["QUEST_SERIAL"]] if os.environ.get("QUEST_SERIAL") else []) + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if check and r.returncode:
        raise SystemExit(f"adb {' '.join(args)}: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def require_quest():
    model = adb("shell", "getprop", "ro.product.model")
    if "quest" not in model.lower():
        raise SystemExit(f"'{model}' isn't a Quest")


def proximity_overridden():
    return "Virtual proximity state: CLOSE" in adb("shell", "dumpsys", "vrpowermanager")


def launch(pkg, activity="android.app.NativeActivity"):
    """Starts an app, and keeps the headset awake for it while nobody wears it."""
    # Some setups keep the proximity override on all the time: remember it, so release() leaves it as it was.
    # A file left by a run that was never stopped holds the real answer; keep it.
    before = "CLOSE" if proximity_overridden() else "NORMAL"
    adb("shell", f"mkdir -p {DEVICE_DIR}; rm -f {DEVICE_DIR}/keep_awake.*; "
                 f"[ -s {DEVICE_DIR}/prox_before ] || echo {before} > {DEVICE_DIR}/prox_before")
    adb("push", KEEP_AWAKE, f"{DEVICE_DIR}/keep_awake.sh")
    adb("shell", "am broadcast -a com.oculus.vrpowermanager.prox_close")
    adb("shell", f"am force-stop {pkg}; am start -n {pkg}/{activity}")
    adb("shell", f"setsid nohup sh {DEVICE_DIR}/keep_awake.sh {pkg} < /dev/null > /dev/null 2>&1 &")


def release(pkg):
    """Stops the app and lets the headset sleep as it did before."""
    adb("shell", f"rm -f {DEVICE_DIR}/keep_awake.pid", check=False)
    adb("shell", "am", "force-stop", pkg, check=False)
    if adb("shell", f"cat {DEVICE_DIR}/prox_before", check=False) == "NORMAL":
        adb("shell", "am broadcast -a com.oculus.vrpowermanager.automation_disable", check=False)
    adb("shell", f"rm -f {DEVICE_DIR}/prox_before", check=False)
