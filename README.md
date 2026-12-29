# Lighthouse Headset Emulator

Wear a Quest as if it were a Lighthouse headset, to find out how living with one would be before buying it.

SteamVR sees a headset tracked by your base stations: a tracker fixed to the Quest gives its position, and the Quest is
only the display. So you get SteamVR's Room Setup and its boundary, one space with your Index or VIVE controllers and
trackers, and tracking that works in the dark. What it can't show you is a real headset's picture, comfort or low delay:
the video comes over Wi-Fi, about 55 to 70 ms late.

Unofficial: not made or supported by Valve, Meta or ALVR.

> **Mind the walls.** With *Pause Quest boundary* on, the Quest doesn't warn you, only SteamVR's boundary does, and that
> relies on the tracker. If the view freezes or jumps, stand still.

## What you need

- A Quest in developer mode, on the same network as the PC, best on 5 or 6 GHz with the PC on a cable
- Base stations and a tracker, fixed firmly to the Quest where they can see it
- Windows, SteamVR, an NVIDIA or AMD graphics card
- [Python](https://python.org) 3.11 or newer and Android's [platform-tools](https://developer.android.com/tools/releases/platform-tools) (`adb`), both on the PATH
- For building: git, CMake, Visual Studio 2022 with C++, [Rust](https://rustup.rs), and LLVM or an Android NDK

Tried with a Quest Pro, a VIVE Tracker 3.0 and an NVIDIA card. Other combinations may well need work.

## Setting it up

```
pip install -r requirements.txt
python build.py
```

This downloads about 100 MB from ALVR's release and its source, and builds for a few minutes. Then connect the Quest by
USB once, open **Lighthouse Headset Emulator**, and allow the PC in the headset. After that it works over Wi-Fi, until the
Quest restarts.

## Using it

1. **Start.** Close your normal SteamVR first; its setup isn't touched. The first time there is no room, like with any new
   headset, so SteamVR opens **Room Setup**.
2. **Learn**, beside Tracker, before you wear it, and again whenever the tracker was moved: pick up the Quest and rotate it
   slowly in all directions until the bar is full.
3. **Clear**, beside Room, forgets the room, and Room Setup opens again.
4. **Stop** closes SteamVR and puts everything back.

**Settings** apply at the next start. What they start out with has been tried the most (*Ultra, 90 Hz, H.264, 150 Mbit/s*);
with HEVC a Quest Pro fell behind above 100 Mbit/s. AV1 needs a Quest 3 or 3S, and on the PC a card that can encode it
(NVIDIA from RTX 40, AMD from RX 7000). *Sharp area* is the part of the picture that isn't shrunk for sending. A larger buffer helps against crackling and adds as much delay. *Two passes* and *Adaptive quality* are for NVIDIA only. The
microphone goes through Steam's virtual "Steam Streaming Microphone", which Windows then uses until you press Stop.

ALVR's settings for tracking, controllers, recentering and frame buffering aren't there: the emulator needs them as they are.

If something is wrong, `data/emulator.log` and SteamVR's logs in `data/logs` say more. They have serial numbers and your
network address in them, so look through them before you share them.

## How it is put together

| | |
|---|---|
| `emulator/window.py` | the window |
| `emulator/session.py` | everything it does and shows |
| `emulator/steamvr.py`, `quest.py`, `alvr.py` | SteamVR on a profile of its own, the Quest through adb, ALVR's settings |
| `emulator/motion.py` | working out how the tracker sits on the Quest |
| `native/` | the small program that asks SteamVR things |
| `alvr-patch/` | what is changed in ALVR, and why |

Tests: `python -m unittest discover tests`; `python build.py helper` runs the native ones.
