# Other people's work in here

| What | Where | Licence |
|---|---|---|
| [ALVR](https://github.com/alvr-org/ALVR), changed | `alvr-patch/alvr-20.14.1.diff` has parts of its source | MIT, below |
| [OpenVR](https://github.com/ValveSoftware/openvr) headers | `third_party/openvr` | BSD 3-Clause, `third_party/openvr/LICENSE` |
| TouchFrame, `quest-watchdog.sh` | `emulator/keep_awake.sh` is derived from it | MIT, `third_party/touchframe/LICENSE` |

`build.py` downloads ALVR's source, its Windows files and its Quest app from ALVR's own release. They aren't part of this
repository. ALVR's Windows release also has FFmpeg under the GPL, which is left out: the driver built here doesn't use it.

SteamVR and adb aren't included either; install them from Valve and Google.

## ALVR

Copyright (c) 2018-2019 polygraphene
Copyright (c) 2020-2024 alvr-org

Permission is hereby granted, free of charge, to any person
obtaining a copy of this software and associated documentation
files (the "Software"), to deal in the Software without
restriction, including without limitation the rights to use,
copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following
conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES
OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
OTHER DEALINGS IN THE SOFTWARE.