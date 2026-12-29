// The headset's position from a Lighthouse tracker.
//
// The Quest is worn as a display: SteamVR's headset gets its pose from a tracker fixed to the Quest and nothing else. The
// Quest's own poses, of itself and of its controllers, go out over UDP (protocol.h) in the Quest's own space, for whoever
// needs them. So the two spaces stay apart, as with a real Lighthouse headset.
//
// Active when the environment variable ALVR_TRACKING_OVERRIDE names a file, read again when it changes:
//   tracker LHR-XXXXXXXX
//   mount qw qx qy qz px py pz     the headset (OpenXR VIEW) in the tracker's axes
//   transit_ms 1.0                 the shortest time a tracking packet takes from the Quest
//   predict_ms HEAD HANDS          how far ahead to show the head's position (not its rotation) and the controllers,
//                                  to make up for the delay of the video; 0 0 without this line
//   quest_ahead_ms 50              how far ahead the Quest app sends its poses: ALVR's max_prediction_ms
//   port 28440
//   universe N                     the base stations' universe, until the tracker says it: SteamVR looks for the room of
//                                  a new headset at once, and opens Room Setup when it doesn't know the universe
// ALVR's settings must have max_prediction_ms below the delay of the video (or the app predicts less than that),
// steamvr_pipeline_frames 0 and no recentering (emulator/alvr.py does that).
#pragma once
#include <cstdint>

#include "bindings.h"

namespace tracking_override {

bool Enabled();
void Start();  // from the driver's Init
void Stop();

// The headset pose for the moment the Quest measured `quest`. False while the tracker isn't tracking.
bool Head(uint64_t timestampNs, const FfiDeviceMotion& quest, FfiDeviceMotion* out);
void Send(const FfiDeviceMotion& head, const FfiDeviceMotion* left, const FfiDeviceMotion* right);
void Button(uint64_t id, const FfiButtonValue& value);
uint64_t Universe();  // the tracker's, before that the one in the file, else 0

}
