# Lighthouse Headset Emulator

Turn your Quest into a not really native SteamVR headset, with a headset tracker and ALVR's streaming!

Note that this project is not practical in any way, and you should use a normal streamer and tools such as Space Calibrator, Space Override or LHSync
for playing games and calibrating play spaces.
This is only for trying/testing out the native SteamVR experience such as room setup and chaperone, with a Quest headset.

Since it uses native SteamVR tracking, roomscale's size requirement of 2m x 1.5m applies as well. I haven't checked if third party tools that alter chaperone work with this.

> **Mind the walls.** With *Pause Quest boundary* on, the Quest doesn't warn you, only SteamVR's boundary does, and that
> relies on the tracker. If the view freezes or jumps, stand still.

> AI Disclaimer: This project has been developed with Claude code.

## What you need

- A Quest with developer mode enabled (ADB enabled), on the same network as the PC
  - Wireless ADB is recommended since streaming uses Wi-Fi anyway, but USB works too.
- SteamVR Base Stations
- A SteamVR tracker, mounted firmly on the headset.
- NVIDIA or AMD graphics card
- SteamVR on Windows
- [Python](https://python.org) 3.11 or newer and Android's [platform-tools](https://developer.android.com/tools/releases/platform-tools) (`adb`), both on the PATH
- For building: git, CMake, Visual Studio 2022 with C++, [Rust](https://rustup.rs), and LLVM or an Android NDK

Tested with a Quest Pro, a VIVE Tracker 3.0 and an NVIDIA card.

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

If something is wrong, `data/emulator.log` and SteamVR's logs in `data/logs` might be helpful.
They have serial numbers and your network address in them, so look through them before you share them.

## Licenses and disclaimers

Licensed under the MIT License. See `LICENSE` for details.

Check `THIRD_PARTY.md` for the tools and libraries used, and their licenses.

This project is not, by any means, made, affiliated, or endorsed by Valve, Meta, or ALVR.
Steam, SteamVR are trademarks of Valve Corporation.
Meta, Meta Quest are trademarks of Meta Platforms, Inc.

## Project structure

| | |
|---|---|
| `emulator/window.py` | the GUI |
| `emulator/session.py` | everything it does and shows |
| `emulator/steamvr.py`, `quest.py`, `alvr.py` | SteamVR profile, Quest adb, ALVR settings |
| `emulator/motion.py` | Headset-Tracker calibration |
| `native/` | SteamVR helper |
| `alvr-patch/` | ALVR modifications |

Tests: `python -m unittest discover tests`; `python build.py helper` runs the native ones.
