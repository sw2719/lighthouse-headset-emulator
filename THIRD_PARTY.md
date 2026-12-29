# Other people's work in here

| What | Where | License |
|---|---|---|
| [ALVR](https://github.com/alvr-org/ALVR), changed | `alvr-patch/alvr-20.14.1.diff` has parts of its source | MIT, `third_party/alvr/LICENSE` |
| [OpenVR](https://github.com/ValveSoftware/openvr) headers | `third_party/openvr` | BSD 3-Clause, `third_party/openvr/LICENSE` |
| TouchFrame, `quest-watchdog.sh` | `emulator/keep_awake.sh` is derived from it | MIT, `third_party/touchframe/LICENSE` |

`build.py` downloads ALVR's source, its Windows files and its Quest app from ALVR's own release. They aren't part of this
repository. ALVR's Windows release also has FFmpeg under the GPL, which is left out: the driver built here doesn't use it.

SteamVR and adb aren't included either. Install them from Valve and Google.
