"""The patched ALVR (alvr-patch/): its settings, the file the patch reads, and starting it with SteamVR.

ALVR's dashboard is not used: it would register ALVR in the normal SteamVR setup.
"""
import json
import math
import os
import re
import time
import urllib.request
import winreg

import numpy as np

from . import motion, quest, steamvr

STREAMER = steamvr.ALVR
SESSION = os.path.join(STREAMER, "session.json")
APK = os.path.join(steamvr.EXTERNAL, "dl", "alvr_client_android.apk")
PKG = "alvr.client.stable"
OVERRIDE = steamvr.OVERRIDE
NOBODY = "LHR-00000000"  # follows no tracker
QUEST_AHEAD = 55  # ms the Quest predicts its poses by; must stay below the delay of the video, 57 ms and up
# ms from decoded until shown to steer SteamVR's frames to. Left alone it wanders between 28 and 40. Below 28 the
# Quest falls back a whole frame; asked for 31 it kept to 31.4 - 33.9 with no frame late.
PHASE = 30
# width: of the picture sent for each eye, before its edges are shrunk; the Quest Pro's own choice is 2144, and beyond
# 2900 or so H.264 can't do both eyes. microphone: the PC's virtual microphone to use, see virtual_microphone().
# color: brightness, contrast, saturation, gamma; 1 leaves the picture as it is. *_buffer: ms.
OPTIONS = {"width": 2688, "fps": 90, "codec": "H264", "mbps": 150, "sharpen": True, "microphone": None, "mute_pc": False,
           "sharp_area": "Medium", "preset": "Speed", "multi_pass": "QuarterResolution", "quantization": "Spatial", "ten_bit": False,
           "color": (1.0, 1.0, 1.0, 1.0), "sound": True, "sound_buffer": 50, "mic_buffer": 50, "protocol": "Udp"}
# The part of the picture sent in full, across and down, and how many times the rest is shrunk. Small is ALVR's own choice.
# Large is as far as H.264 goes at 2688, see sent_width().
SHARP_AREAS = {"Small": (0.45, 0.4, 4.0, 5.0), "Medium": (0.55, 0.5, 3.0, 3.0), "Large": (0.62, 0.58, 3.0, 3.0)}
NVENC_PRESETS = {"Speed": "P1", "Balanced": "P3", "Quality": "P5"}  # AMD's have the names themselves; ALVR: beyond P5 too slow
GRIP_AGAIN = {"left_controller_position_offset": [0.005, 0.005, 0.0], "left_controller_rotation_offset": [15.0, 0.0, 0.0]}


# ---------------------------------------------------------------- ALVR's settings

def request(what):
    r = urllib.request.Request("http://127.0.0.1:8082/api/dashboard-request", data=json.dumps(what).encode(),
                               headers={"X-ALVR": "true", "Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=3) as f:
        return f.read()


def put(tree, path, value):
    *keys, last = path.split(".")
    for k in keys:
        tree = tree[k]
    if last not in tree:
        raise KeyError(path)
    tree[last] = value


def sent_width(width, sharp_area):
    """Of the video, both eyes side by side (ALVR's FFR.cpp). H.264 can do 4096."""
    center, _, shrink, _ = SHARP_AREAS[sharp_area]
    edge = math.ceil((1 - center) * width / (2 * shrink)) * 2 * shrink
    return 2 * 32 * math.ceil((width - edge + edge / shrink) / 32)


def virtual_microphone():
    """Sound sent to such a device's speaker side comes out of its microphone side. Steam brings one along. Its name, or
    None: with the microphone on and no such device ALVR would refuse to connect at all."""
    found = []
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as devices:
        for i in range(winreg.QueryInfoKey(devices)[0]):
            try:
                name = winreg.EnumKey(devices, i)
                with winreg.OpenKey(devices, name) as d, winreg.OpenKey(devices, name + r"\Properties") as p:
                    if winreg.QueryValueEx(d, "DeviceState")[0] == 1:
                        found.append(winreg.QueryValueEx(p, "{b3f8fa53-0004-438e-9003-51a46e139bfc},6")[0])
            except OSError:
                continue
    return next((n for n in ("Steam Streaming Microphone",) if n in found), None)


def configure(**options):
    """What the override needs (TrackingOverride.h), and a picture good enough to judge by. options: see OPTIONS."""
    o = {**OPTIONS, **options}
    with open(SESSION, encoding="utf-8") as f:
        s = json.load(f)
    t = s["session_settings"]
    put(t, "headset.max_prediction_ms", QUEST_AHEAD)
    write_override(quest_ahead_ms=QUEST_AHEAD, predict_ms=[QUEST_AHEAD, 10], phase_ms=round(PHASE * 90 / o["fps"], 1))
    put(t, "headset.position_recentering_mode.variant", "Disabled")
    put(t, "headset.rotation_recentering_mode.variant", "Disabled")
    put(t, "headset.controllers.enabled", True)
    c = t["headset"]["controllers"]["content"]
    # Only for a program that takes the Quest's own poses from the patch (native/protocol.h): the app turns the grip by
    # -15 deg and moves it by (-5, -5, 0) mm (left; client_openxr/src/interaction.rs), this takes it back exactly.
    for k, x in GRIP_AGAIN.items():
        c[k] = {**c[k], "content": x} if isinstance(c[k], dict) else x
    put(c, "steamvr_pipeline_frames", 0.0)  # or the app predicts the controllers less far than the headset
    put(c, "linear_velocity_cutoff", 0.0)
    put(c, "angular_velocity_cutoff", 0.0)
    put(c, "hand_skeleton.enabled", False)
    put(t, "audio.microphone.enabled", bool(o["microphone"]))
    if o["microphone"]:
        named = {"NameSubstring": o["microphone"], "Index": 0, "variant": "NameSubstring"}
        put(t, "audio.microphone.content.devices", {"Custom": {"sink": named, "source": named}, "variant": "Custom"})
    put(t, "audio.microphone.content.buffering.average_buffering_ms", o["mic_buffer"])
    put(t, "audio.game_audio.enabled", o["sound"])
    put(t, "audio.game_audio.content.mute_when_streaming", o["mute_pc"])
    put(t, "audio.game_audio.content.buffering.average_buffering_ms", o["sound_buffer"])
    put(t, "connection.stream_protocol.variant", o["protocol"])
    put(t, "video.preferred_codec.variant", o["codec"])  # with HEVC the Quest Pro's decoder falls behind at 150 Mbit/s
    put(t, "video.preferred_fps", float(o["fps"]))
    put(t, "video.bitrate.mode.variant", "ConstantMbps")
    put(t, "video.bitrate.mode.ConstantMbps", o["mbps"])
    for k in ("transcoding_view_resolution", "emulated_headset_view_resolution"):
        put(t, f"video.{k}.variant", "Absolute")
        put(t, f"video.{k}.Absolute.width", o["width"])
    put(t, "video.clientside_post_processing.enabled", o["sharpen"])  # the Quest's own sharpening, for text
    put(t, "video.max_buffering_frames", 1.0)  # 2 costs another 5 ms or so of delay
    encoder = "video.encoder_config."
    put(t, encoder + "quality_preset.variant", o["preset"])
    put(t, encoder + "nvenc.quality_preset.variant", NVENC_PRESETS[o["preset"]])
    put(t, encoder + "nvenc.multi_pass.variant", o["multi_pass"])
    put(t, encoder + "nvenc.adaptive_quantization_mode.variant", o["quantization"])
    put(t, encoder + "use_10bit", o["ten_bit"])
    put(t, encoder + "server_overrides_use_10bit", o["ten_bit"])  # the Quest app asks for 8
    put(t, "video.color_correction.enabled", any(x != 1 for x in o["color"]))
    brightness, contrast, saturation, gamma = o["color"]
    for k, v in {"brightness": brightness - 1, "contrast": contrast - 1, "saturation": saturation - 1, "gamma": gamma, "sharpening": 0.0}.items():
        put(t, "video.color_correction.content." + k, round(v, 2))
    for k, v in zip(("center_size_x", "center_size_y", "edge_ratio_x", "edge_ratio_y"), SHARP_AREAS[o["sharp_area"]]):
        put(t, "video.foveated_encoding.content." + k, v)
    put(t, "extra.open_setup_wizard" if "open_setup_wizard" in t["extra"] else "open_setup_wizard", False)
    with open(SESSION, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)


# ---------------------------------------------------------------- the override file

def read_override():
    out = {}
    if os.path.exists(OVERRIDE):
        with open(OVERRIDE, encoding="utf-8") as f:
            for line in f:
                key, *rest = line.split()
                out[key] = rest
    return out


def write_override(**changes):
    values = {**read_override(), **{k: [str(x) for x in (v if isinstance(v, (list, tuple, np.ndarray)) else [v])] for k, v in changes.items()}}
    values.setdefault("transit_ms", ["1.0"])
    with open(OVERRIDE + ".part", "w", encoding="utf-8") as f:
        f.writelines(f"{k} {' '.join(v)}\n" for k, v in values.items())
    os.replace(OVERRIDE + ".part", OVERRIDE)


def learned(serial, a, b):
    """Works out how the tracker sits on the Quest from the rows of both, and saves it if it is good enough."""
    late, fit = motion.find_delay(a, b)
    pick = lambda rows: {r[0]: [r[0], *r[5:]] for r in rows}
    da, db = pick(a), pick(b)
    times = sorted(set(da) & set(db))
    ta, tb = np.array([da[t] for t in times]), np.array([db[t] for t in times])
    axes = motion.axes_turned(ta)
    q, p, mm, deg = motion.mount_from(ta, tb)
    print(f"timing: the Quest is {late * 1000:+.1f} ms against its tracker (agreement {fit:.3f}); turned about its axes by {axes.round(0)} deg")
    print(f"the tracker sits {1000 * np.linalg.norm(p):.0f} mm from the eyes; the fit leaves {mm:.1f} mm, {deg:.2f} deg")
    if axes[1] < 10 or fit < 0.95 or mm > 10 or deg > 1:
        return False
    write_override(tracker=serial, mount=[f"{x:.7f}" for x in (*q, *p)])
    return True


# ---------------------------------------------------------------- running it

def start(**options):
    if steamvr.running("vrserver.exe"):
        raise SystemExit("SteamVR is already running: close it first")
    configure(**options)
    for _ in range(2):
        before = session()["openvr_config"]  # before starting: an app that is still open connects at once
        steamvr.start()
        connect()
        time.sleep(1)
        if session()["openvr_config"] == before:
            return
        # SteamVR reads the picture size when it starts, and ALVR knows it only once the Quest is connected.
        print("the Quest asks for another picture than SteamVR started with: once more")
        steamvr.stop()
        configure(**options)
    raise SystemExit("the picture size keeps changing: SteamVR is closed")


def first():
    """Lets ALVR write its default settings once."""
    steamvr.start()
    for _ in range(20):
        if os.path.exists(SESSION):
            break
        time.sleep(0.5)
    steamvr.stop()
    configure()
    print("settings written")


def connect():
    """Starts the app on the Quest and lets it in."""
    quest.require_quest()
    if PKG not in quest.adb("shell", "pm", "list", "packages", PKG):
        quest.adb("install", "-r", "-g", APK, timeout=180)
    quest.launch(PKG)
    for _ in range(40):
        time.sleep(1)
        clients = session()["client_connections"]
        for name, c in clients.items():
            if not c["trusted"]:
                request({"UpdateClientList": {"hostname": name, "action": "Trust"}})
                print("let in:", name)
        if any(c["connection_state"] == "Streaming" for c in clients.values()):
            print("streaming")
            wifi_width()
            return
    print("on the Quest: " + quest.adb("shell", "dumpsys activity activities | grep -m1 topResumed", check=False).strip())
    print("not streaming yet: " + json.dumps({n: [c["trusted"], c["connection_state"], c["current_ip"]] for n, c in clients.items()}))


def link_speed(status):
    """(the Quest's Wi-Fi link now, the most it and this router can do), Mbit/s, from `cmd wifi status`; 0: not known."""
    most = lambda pattern: max((int(x) for x in re.findall(pattern, status)), default=0)
    return most(r"(?<!Supported )[RT]x Link speed: (\d+)Mbps"), most(r"Max Supported [RT]x Link speed: (\d+)Mbps")


def link_slow(now, best):
    """Fallen back to half the channel width or worse, 160 to 80 MHz say: then the video stalls every few seconds. On a
    router that only does 80 MHz the same speed is as good as it gets."""
    return 0 < now < 0.6 * best


def wifi_width():
    now, best = link_speed(quest.adb("shell", "cmd wifi status", check=False))
    if link_slow(now, best):
        print(f"the Quest's Wi-Fi link is down to {now} of {best} Mbit/s: turn its Wi-Fi off and on")


def session():
    with open(SESSION, encoding="utf-8") as f:
        return json.load(f)
