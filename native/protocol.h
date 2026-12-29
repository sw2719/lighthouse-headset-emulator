// How the patched ALVR hands out the Quest's own poses over UDP, on this PC. Little-endian, packed. The emulator reads the
// headset's (emulator/session.py, quest_position) to learn how the tracker sits on it.
//
//   ALVR -> listener   State       every tracking sample
//   listener -> ALVR   Ping        to the address State came from, for matching the two clocks
//   ALVR -> listener   Pong
//   listener -> ALVR   Haptic      vibrates a controller
//
// Poses are OpenXR's: the headset's VIEW space and the controllers' grip poses, in one space of the source's
// (STAGE), +x right, +y up, -z forward. Velocities are in that space too.
#pragma once
#include <cstdint>

namespace tp {

constexpr uint16_t kPort = 28440;
constexpr uint32_t kStateMagic = 0x31535054;   // "TPS1"
constexpr uint32_t kPingMagic = 0x31495054;    // "TPI1"
constexpr uint32_t kPongMagic = 0x314F5054;    // "TPO1"
constexpr uint32_t kHapticMagic = 0x31485054;  // "TPH1"

enum PoseFlags : uint8_t {
    kOrientationValid = 1, kPositionValid = 2, kOrientationTracked = 4, kPositionTracked = 8,
    kActive = 16,  // the device is there; a controller that was put down isn't
};
enum Buttons : uint16_t {
    kBtnLowerClick = 1 << 0,  // A right, X left
    kBtnUpperClick = 1 << 1,  // B right, Y left
    kBtnSystemClick = 1 << 2, // Menu on the left. The right Meta button belongs to the Quest.
    kBtnStickClick = 1 << 3,
    kBtnLowerTouch = 1 << 4,
    kBtnUpperTouch = 1 << 5,
    kBtnStickTouch = 1 << 6,
    kBtnThumbrestTouch = 1 << 7,
    kBtnTriggerTouch = 1 << 8,
};

#pragma pack(push, 1)
struct PoseState {
    uint8_t flags;
    float pos[3];
    float rot[4];  // x, y, z, w
    float lin_vel[3];
    float ang_vel[3];
};
struct HandState {
    PoseState pose;
    uint8_t battery;  // 0 to 100; 255 unknown
    uint16_t buttons;
    float trigger, grip, stick_x, stick_y;
    float trigger_curl, trigger_slide, thumbrest_force, stylus_force;  // on controllers that have them, else 0
};
struct State {
    uint32_t magic;
    uint32_t seq;
    uint64_t sample_time_ns;  // source clock: when the poses were true
    PoseState head;
    HandState hand[2];  // left, right
};
struct Ping { uint32_t magic, seq; uint64_t driver_time_ns; };
struct Pong { uint32_t magic, seq; uint64_t driver_time_ns, source_time_ns; };
struct Haptic { uint32_t magic; uint8_t hand; float amplitude, frequency, duration_s; };
#pragma pack(pop)

static_assert(sizeof(PoseState) == 53 && sizeof(HandState) == 88 && sizeof(State) == 245, "layout");
static_assert(sizeof(Ping) == 16 && sizeof(Pong) == 24 && sizeof(Haptic) == 17, "layout");

}  // namespace tp
