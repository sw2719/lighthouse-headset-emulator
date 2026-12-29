# What is changed in ALVR

ALVR 20.14.1's SteamVR driver, so that the headset is tracked by a Lighthouse tracker. The app on the Quest is ALVR's own.
`build.py` applies `alvr-20.14.1.diff` and adds the other files.

- **`TrackingOverride`**: the headset's position comes from the tracker, not from the Quest. The Quest's own poses go out
  over UDP instead (`native/protocol.h`): the emulator learns from them how the tracker sits, and another program could
  use them. The header explains the file that controls it.
- **`HeadPrediction.h`**: turns are drawn for where the head is about to be, or fast ones would show black edges.
- **`frame_phase.rs`** (in the diff) keeps SteamVR's frames in step with the Quest's display, which saves a few ms and
  keeps the delay even. Its tests: `cargo test -p alvr_server_core frame_phase` in `external/alvr-src`.

ALVR is MIT licensed, see `THIRD_PARTY.md`.
