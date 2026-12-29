#!/usr/bin/env python3
"""Fetches ALVR, patches and builds its driver, and builds the emulator's own helper. Run it once, and after changing
anything in native/ or alvr-patch/:

    python build.py              everything that is missing or changed
    python build.py helper       only the helper, and its tests

Needs git, CMake, Visual Studio 2022 with C++, Rust (https://rustup.rs) and libclang (from LLVM or an Android NDK).
Downloads go to external/, which git ignores. ALVR's own releases are used, checked against the hashes below.
"""
import glob
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
EXTERNAL, OUT = os.path.join(ROOT, "external"), os.path.join(ROOT, "build")
SOURCE, STREAMER = os.path.join(EXTERNAL, "alvr-src"), os.path.join(EXTERNAL, "alvr")
VERSION = "v20.14.1"
RELEASE = f"https://github.com/alvr-org/ALVR/releases/download/{VERSION}/"
FILES = {"alvr_streamer_windows.zip": "6fbb85432822e9e3162d29b2919cd843bd9805262aef0c4797ffec7c57654a83",
         "alvr_client_android.apk": "be68feeb02665e3d69f1cdbcabf38ea4d15c42868a7ec6b5e698dbefee4e4e36"}
PATCH = os.path.join(ROOT, "alvr-patch", "alvr-20.14.1.diff")
ADDED = ["alvr-patch/TrackingOverride.cpp", "alvr-patch/TrackingOverride.h", "alvr-patch/HeadPrediction.h", "native/pose.h", "native/protocol.h"]


def run(*cmd, **more):
    print(">", " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd)), flush=True)
    subprocess.check_call(cmd, **more)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def fetch():
    folder = os.path.join(EXTERNAL, "dl")
    os.makedirs(folder, exist_ok=True)
    for name, expected in FILES.items():
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            print("downloading", RELEASE + name, flush=True)
            urllib.request.urlretrieve(RELEASE + name, path + ".part")
            os.replace(path + ".part", path)
        if sha256(path) != expected:
            sys.exit(f"{path} is not the file that was expected: delete it and try again")
    if not os.path.isdir(STREAMER):
        with zipfile.ZipFile(os.path.join(folder, "alvr_streamer_windows.zip")) as z:
            # Not FFmpeg, which is under the GPL and only for ALVR's software encoder: the driver built here has none.
            ffmpeg = ("avcodec", "avdevice", "avfilter", "avformat", "avutil", "postproc", "swresample", "swscale", "ffmpeg")
            z.extractall(STREAMER, [n for n in z.namelist() if not os.path.basename(n).lower().startswith(ffmpeg) and not n.endswith(".pdb")])
    if not os.path.isdir(SOURCE):
        run("git", "-c", "core.autocrlf=false", "clone", "--depth", "1", "--branch", VERSION, "--recurse-submodules", "--shallow-submodules",
            "https://github.com/alvr-org/ALVR", SOURCE)


def patch():
    git = ["git", "-C", SOURCE]
    if subprocess.run([*git, "apply", "--check", "--reverse", PATCH], capture_output=True).returncode:  # not in yet
        run(*git, "apply", PATCH)
    for name in ADDED:
        target = os.path.join(SOURCE, "alvr", "server_openvr", "cpp", "alvr_server", os.path.basename(name))
        if not os.path.exists(target) or sha256(target) != sha256(os.path.join(ROOT, name)):  # or cargo builds it again
            shutil.copyfile(os.path.join(ROOT, name), target)


def libclang():
    if os.environ.get("LIBCLANG_PATH"):
        return os.environ["LIBCLANG_PATH"]
    sdk = os.environ.get("ANDROID_HOME") or os.path.join(os.environ["LOCALAPPDATA"], "Android", "Sdk")
    found = glob.glob(r"C:\Program Files\LLVM\bin\libclang.dll") + sorted(
        glob.glob(os.path.join(sdk, "ndk", "*", "toolchains", "llvm", "prebuilt", "windows-x86_64", "bin", "libclang.dll")), reverse=True)
    if not found:
        sys.exit("libclang is missing: install LLVM, or set LIBCLANG_PATH")
    return os.path.dirname(found[0])


def driver():
    cargo = shutil.which("cargo")
    if not cargo:
        sys.exit("Rust is missing: https://rustup.rs")
    run(cargo, "build", "--release", "--locked", "-p", "alvr_server_openvr", cwd=SOURCE, env=dict(os.environ, LIBCLANG_PATH=libclang()))
    target = os.environ.get("CARGO_TARGET_DIR") or os.path.join(SOURCE, "target")
    shutil.copy2(os.path.join(target, "release", "alvr_server_openvr.dll"), os.path.join(STREAMER, "bin", "win64", "driver_alvr_server.dll"))


def helper():
    cmake = os.path.join(OUT, "cmake")
    if not os.path.exists(os.path.join(cmake, "CMakeCache.txt")):
        run("cmake", "-S", os.path.join(ROOT, "native"), "-B", cmake, "-G", "Visual Studio 17 2022", "-A", "x64")
    run("cmake", "--build", cmake, "--config", "Release", "--", "-m", "-v:m", "-nologo")
    for test in ("test_pose", "test_head_prediction"):
        run(os.path.join(cmake, "Release", test + ".exe"))
    shutil.copy2(os.path.join(cmake, "Release", "steamvr_client.exe"), OUT)


def shortcut():
    """Beside this file, for opening the emulator with a double click."""
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    name = os.path.join(ROOT, "Lighthouse Headset Emulator")
    quote = lambda s: "'" + s.replace("'", "''") + "'"
    run("powershell", "-NoProfile", "-Command", f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({quote(name + '.lnk')}); "
        f"$s.TargetPath = {quote(pythonw)}; $s.Arguments = {quote(chr(34) + os.path.join(ROOT, 'lh_headset_emulator.pyw') + chr(34))}; $s.WorkingDirectory = {quote(ROOT)}; $s.Save()")


def main():
    what = sys.argv[1:]
    if what not in ([], ["helper"]):
        sys.exit(__doc__)
    if not what:
        fetch()
        patch()
        driver()
    helper()
    shortcut()
    print("done: open 'Lighthouse Headset Emulator'")


if __name__ == "__main__":
    main()
