#include "TrackingOverride.h"

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fstream>
#include <map>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>

#include <sys/stat.h>

#include "HeadPrediction.h"
#include "Logger.h"
#include "Paths.h"
#include "openvr_driver_wrap.h"
#include "pose.h"
#include "protocol.h"

namespace {

using emu::Motion;
using emu::Pose;
using emu::Q;
using emu::V3;

double Now() {
    static const double period = [] { LARGE_INTEGER f; QueryPerformanceFrequency(&f); return 1.0 / double(f.QuadPart); }();
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return double(c.QuadPart) * period;
}

// ---------------------------------------------------------------- settings file

struct Config {
    std::string tracker;
    Pose mount;
    double transit = 0.001;
    double predict_head = 0, predict_hands = 0;  // s
    double quest_ahead = 0;                      // s
    int port = tp::kPort;
    uint64_t universe = 0;
};
std::mutex g_config_mutex;
Config g_config;

const char* ConfigPath() {
    static const std::string path = [] { const char* p = std::getenv("ALVR_TRACKING_OVERRIDE"); return std::string(p ? p : ""); }();
    return path.empty() ? nullptr : path.c_str();
}
Config GetConfig() {
    std::lock_guard<std::mutex> lk(g_config_mutex);
    return g_config;
}
void ReadConfig() {
    static long long read = -1;
    struct _stat64 st;
    if (_stat64(ConfigPath(), &st) || st.st_mtime == read) return;
    read = st.st_mtime;
    std::ifstream f(ConfigPath());
    Config c;
    for (std::string line; std::getline(f, line);) {
        std::istringstream s(line);
        std::string key;
        s >> key;
        if (key == "tracker") s >> c.tracker;
        else if (key == "port") s >> c.port;
        else if (key == "universe") s >> c.universe;
        else if (key == "transit_ms") { s >> c.transit; c.transit /= 1000; }
        else if (key == "predict_ms") {
            double head = 0, hands = 0;
            if (s >> head >> hands) { c.predict_head = std::clamp(head, 0.0, 90.0) / 1000; c.predict_hands = std::clamp(hands, 0.0, 90.0) / 1000; }
        }
        else if (key == "quest_ahead_ms") { s >> c.quest_ahead; c.quest_ahead = std::clamp(c.quest_ahead, 0.0, 90.0) / 1000; }
        else if (key == "mount") {
            Pose m;
            if (s >> m.q.w >> m.q.x >> m.q.y >> m.q.z >> m.p.x >> m.p.y >> m.p.z) { m.q = emu::Normalized(m.q); c.mount = m; }
        }
    }
    Info("Tracking override: headset follows %s", c.tracker.c_str());
    std::lock_guard<std::mutex> lk(g_config_mutex);
    g_config = c;
}

// ---------------------------------------------------------------- the tracker's recent path

struct Sample { double t; Motion m; };
std::mutex g_path_mutex;
std::deque<Sample> g_path;
std::atomic<uint64_t> g_universe { 0 };

uint32_t FindTracker(const std::string& serial) {
    for (uint32_t i = 1; i < vr::k_unMaxTrackedDeviceCount && !serial.empty(); i++) {
        auto c = vr::VRProperties()->TrackedDeviceToPropertyContainer(i);
        vr::ETrackedPropertyError e = vr::TrackedProp_Success;
        if (vr::VRProperties()->GetStringProperty(c, vr::Prop_SerialNumber_String, &e) != serial || e != vr::TrackedProp_Success) continue;
        uint64_t u = vr::VRProperties()->GetUint64Property(c, vr::Prop_CurrentUniverseId_Uint64, &e);
        if (e == vr::TrackedProp_Success && u) g_universe = u;
        return i;
    }
    return vr::k_unTrackedDeviceIndexInvalid;
}

void Record() {
    static uint32_t tracker = vr::k_unTrackedDeviceIndexInvalid;
    static double next_search = 0;
    double now = Now();
    if (now >= next_search) {
        next_search = now + 1;
        ReadConfig();
        tracker = FindTracker(GetConfig().tracker);
    }
    if (tracker == vr::k_unTrackedDeviceIndexInvalid) return;
    vr::TrackedDevicePose_t p[vr::k_unMaxTrackedDeviceCount];
    vr::VRServerDriverHost()->GetRawTrackedDevicePoses(0, p, tracker + 1);
    const auto& t = p[tracker];
    if (!t.bDeviceIsConnected || !t.bPoseIsValid || t.eTrackingResult != vr::TrackingResult_Running_OK) return;
    double r[3][3];
    for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) r[i][j] = t.mDeviceToAbsoluteTracking.m[i][j];
    Sample s;
    s.t = now;
    s.m.pose = { emu::FromMatrix(r), { t.mDeviceToAbsoluteTracking.m[0][3], t.mDeviceToAbsoluteTracking.m[1][3], t.mDeviceToAbsoluteTracking.m[2][3] } };
    s.m.velocity = { t.vVelocity.v[0], t.vVelocity.v[1], t.vVelocity.v[2] };
    s.m.angular_velocity = { t.vAngularVelocity.v[0], t.vAngularVelocity.v[1], t.vAngularVelocity.v[2] };
    std::lock_guard<std::mutex> lk(g_path_mutex);
    g_path.push_back(s);
    while (g_path.front().t < now - 1) g_path.pop_front();
}

// Where the tracker was at time t: between two records, or a little ahead of the newest.
bool TrackerAt(double t, Pose* out) {
    std::lock_guard<std::mutex> lk(g_path_mutex);
    if (g_path.size() < 2 || t < g_path.front().t || t > g_path.back().t + 0.1) return false;
    if (t >= g_path.back().t) {
        const Motion& m = g_path.back().m;
        double dt = t - g_path.back().t, w = emu::Len(m.angular_velocity), half = w * dt / 2;
        out->p = m.pose.p + m.velocity * dt;
        V3 a = w > 1e-6 ? m.angular_velocity * (std::sin(half) / w) : V3 {};
        out->q = emu::Normalized(emu::Mul({ std::cos(half), a.x, a.y, a.z }, m.pose.q));
        return true;
    }
    size_t lo = 0, hi = g_path.size() - 1;
    while (hi - lo > 1) { size_t mid = (lo + hi) / 2; (g_path[mid].t <= t ? lo : hi) = mid; }
    const Sample &a = g_path[lo], &b = g_path[hi];
    if (b.t - a.t > 0.1) return false;  // it was lost in between
    double k = (t - a.t) / (b.t - a.t);
    Q q = b.m.pose.q;
    const Q& p = a.m.pose.q;
    if (p.w * q.w + p.x * q.x + p.y * q.y + p.z * q.z < 0) q = { -q.w, -q.x, -q.y, -q.z };
    out->q = emu::Normalized({ p.w + (q.w - p.w) * k, p.x + (q.x - p.x) * k, p.y + (q.y - p.y) * k, p.z + (q.z - p.z) * k });
    out->p = a.m.pose.p + (b.m.pose.p - a.m.pose.p) * k;
    return true;
}

// ---------------------------------------------------------------- the Quest's clock

// Packets carry the Quest's time. The fastest of the last seconds shows how far that is from ours, but for the
// transit time, so a packet that was held up on the way still gets the time it was measured at.
struct QuestClock {
    std::deque<std::pair<double, double>> arrivals;  // our time, our time - the Quest's
    double ToOurs(double quest, double now, double transit) {
        arrivals.push_back({ now, now - quest });
        while (arrivals.front().first < now - 5) arrivals.pop_front();
        double least = arrivals.front().second;
        for (auto& a : arrivals) if (a.second < least) least = a.second;
        return quest + least - transit;
    }
} g_clock;
double g_sample_time = 0;  // of the packet being handled; ALVR handles them on one thread
head_prediction::Measured g_measured;
head_prediction::Between g_between;
Pose g_quest;  // the Quest's own pose at g_sample_time, in its own space

// ---------------------------------------------------------------- the driver's protocol

SOCKET g_socket = INVALID_SOCKET;
std::atomic<bool> g_running { false };
std::thread g_record_thread, g_receive_thread;
std::mutex g_buttons_mutex;
struct Buttons { uint16_t bits = 0; float trigger = 0, grip = 0, x = 0, y = 0; } g_buttons[2];

sockaddr_in Driver() {
    sockaddr_in a {};
    a.sin_family = AF_INET;
    a.sin_port = htons(uint16_t(GetConfig().port));
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    return a;
}
void SendToDriver(const void* data, int size) {
    sockaddr_in to = Driver();
    sendto(g_socket, static_cast<const char*>(data), size, 0, reinterpret_cast<sockaddr*>(&to), sizeof(to));
}

// ahead: s to carry the pose forward at its speed, or back.
void Fill(tp::PoseState* out, const FfiDeviceMotion* m, double ahead = 0) {
    out->rot[3] = 1;
    if (!m) return;
    out->flags = 31;
    std::memcpy(out->pos, m->position, sizeof(out->pos));
    const float q[4] = { m->orientation.x, m->orientation.y, m->orientation.z, m->orientation.w };
    std::memcpy(out->rot, q, sizeof(q));
    std::memcpy(out->lin_vel, m->linearVelocity, sizeof(out->lin_vel));
    // ALVR has turned the angular velocity into the device's own axes: back into the space's.
    V3 w = emu::Rot({ q[3], q[0], q[1], q[2] }, { m->angularVelocity[0], m->angularVelocity[1], m->angularVelocity[2] });
    const float a[3] = { float(w.x), float(w.y), float(w.z) };
    std::memcpy(out->ang_vel, a, sizeof(a));
    if (ahead == 0) return;
    for (int i = 0; i < 3; i++) out->pos[i] += float(m->linearVelocity[i] * ahead);
    double speed = emu::Len(w), half = speed * ahead / 2;
    V3 v = speed > 1e-6 ? w * (std::sin(half) / speed) : V3 {};
    Q r = emu::Normalized(emu::Mul({ std::cos(half), v.x, v.y, v.z }, { q[3], q[0], q[1], q[2] }));
    const float turned[4] = { float(r.x), float(r.y), float(r.z), float(r.w) };
    std::memcpy(out->rot, turned, sizeof(turned));
}

void Receive() {
    while (g_running) {
        char buf[256];
        sockaddr_in from {};
        int len = sizeof(from), n = recvfrom(g_socket, buf, sizeof(buf), 0, reinterpret_cast<sockaddr*>(&from), &len);
        double now = Now();
        uint32_t magic = 0;
        if (n < 4) { if (WSAGetLastError() != WSAETIMEDOUT) Sleep(5); continue; }
        std::memcpy(&magic, buf, 4);
        if (magic == tp::kPingMagic && n == sizeof(tp::Ping)) {
            tp::Ping p;
            std::memcpy(&p, buf, sizeof(p));
            tp::Pong o { tp::kPongMagic, p.seq, p.driver_time_ns, uint64_t(now * 1e9) };  // sample times are on our clock already
            SendToDriver(&o, sizeof(o));
        } else if (magic == tp::kHapticMagic && n == sizeof(tp::Haptic)) {
            tp::Haptic p;
            std::memcpy(&p, buf, sizeof(p));
            HapticsSend(p.hand == 0 ? HAND_LEFT_ID : HAND_RIGHT_ID, p.duration_s, p.frequency, p.amplitude);
        }
    }
}

}

namespace tracking_override {

bool Enabled() { return ConfigPath() != nullptr; }

void Start() {
    if (!Enabled() || g_running) return;
    ReadConfig();
    WSADATA wsa;
    WSAStartup(MAKEWORD(2, 2), &wsa);
    g_socket = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    sockaddr_in a {};
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    bind(g_socket, reinterpret_cast<sockaddr*>(&a), sizeof(a));
    DWORD timeout = 100, off = 0, bytes = 0;
    setsockopt(g_socket, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char*>(&timeout), sizeof(timeout));
    WSAIoctl(g_socket, _WSAIOW(IOC_VENDOR, 12), &off, sizeof(off), nullptr, 0, &bytes, nullptr, nullptr);
    g_running = true;
    g_record_thread = std::thread([] { while (g_running) { Record(); Sleep(1); } });
    g_receive_thread = std::thread(Receive);
}

void Stop() {
    if (!g_running.exchange(false)) return;
    g_record_thread.join();
    g_receive_thread.join();
    closesocket(g_socket);
    WSACleanup();
}

bool Head(uint64_t timestampNs, const FfiDeviceMotion& quest, FfiDeviceMotion* out) {
    Config c = GetConfig();
    g_sample_time = g_clock.ToOurs(double(timestampNs) * 1e-9, Now(), c.transit);
    *out = quest;
    const Pose ahead { emu::Normalized({ quest.orientation.w, quest.orientation.x, quest.orientation.y, quest.orientation.z }),
                       { quest.position[0], quest.position[1], quest.position[2] } };
    g_quest = g_measured.Update(double(timestampNs) * 1e-9, ahead, c.quest_ahead);
    Pose t;
    if (!TrackerAt(g_sample_time, &t)) return false;
    Pose h = emu::Compose(t, c.mount);
    // The Quest turns each picture from the rotation it was drawn for to where the head is when it is shown. It takes
    // that rotation to be the one it sent, so ours must be the same one, seen from Lighthouse space: the tracker says
    // how the spaces are turned, the Quest how far ahead to look.
    const Q between = g_between.Update(g_sample_time, h.q, g_quest.q);
    if (c.quest_ahead > 0) h.q = emu::Normalized(emu::Mul(between, ahead.q));
    // It does nothing about the position, so that is ours to predict.
    Pose later;
    if (c.predict_head > 0 && TrackerAt(g_sample_time + c.predict_head, &later)) h.p = emu::Compose(later, c.mount).p;
    out->orientation = { float(h.q.x), float(h.q.y), float(h.q.z), float(h.q.w) };
    out->position[0] = float(h.p.x);
    out->position[1] = float(h.p.y);
    out->position[2] = float(h.p.z);
    return true;
}

void Send(const FfiDeviceMotion& head, const FfiDeviceMotion* left, const FfiDeviceMotion* right) {
    static uint32_t seq = 0;
    tp::State s {};
    s.magic = tp::kStateMagic;
    s.seq = ++seq;
    s.sample_time_ns = uint64_t(g_sample_time * 1e9);
    // For comparing it with the tracker: as measured.
    FfiDeviceMotion measured = head;
    measured.orientation = { float(g_quest.q.x), float(g_quest.q.y), float(g_quest.q.z), float(g_quest.q.w) };
    measured.position[0] = float(g_quest.p.x);
    measured.position[1] = float(g_quest.p.y);
    measured.position[2] = float(g_quest.p.z);
    Fill(&s.head, &measured);
    const FfiDeviceMotion* hands[2] = { left, right };
    const Config c = GetConfig();
    const double ahead = c.predict_hands - c.quest_ahead;  // the app has carried them forward already
    for (int h = 0; h < 2; h++) {
        auto& o = s.hand[h];
        Fill(&o.pose, hands[h], ahead);
        o.battery = 255;
        if (!hands[h]) continue;
        std::lock_guard<std::mutex> lk(g_buttons_mutex);
        const Buttons& b = g_buttons[h];
        o.buttons = b.bits;
        o.trigger = b.trigger;
        o.grip = b.grip;
        o.stick_x = b.x;
        o.stick_y = b.y;
    }
    SendToDriver(&s, sizeof(s));
}

void Button(uint64_t id, const FfiButtonValue& value) {
    struct Target { int hand; uint16_t bit; float Buttons::*axis; };
    static const std::map<uint64_t, Target> targets = [] {
        std::map<uint64_t, Target> m;
        for (int h = 0; h < 2; h++) {
            const std::string base = h == 0 ? "/user/hand/left/input/" : "/user/hand/right/input/";
            auto bit = [&](const char* path, uint16_t b) { m[PathStringToHash((base + path).c_str())] = { h, b, nullptr }; };
            auto axis = [&](const char* path, float Buttons::*a) { m[PathStringToHash((base + path).c_str())] = { h, 0, a }; };
            bit(h == 0 ? "x/click" : "a/click", tp::kBtnLowerClick);
            bit(h == 0 ? "x/touch" : "a/touch", tp::kBtnLowerTouch);
            bit(h == 0 ? "y/click" : "b/click", tp::kBtnUpperClick);
            bit(h == 0 ? "y/touch" : "b/touch", tp::kBtnUpperTouch);
            if (h == 0) bit("menu/click", tp::kBtnSystemClick);
            bit("thumbstick/click", tp::kBtnStickClick);
            bit("thumbstick/touch", tp::kBtnStickTouch);
            bit("thumbrest/touch", tp::kBtnThumbrestTouch);
            bit("trigger/touch", tp::kBtnTriggerTouch);
            axis("trigger/value", &Buttons::trigger);
            axis("squeeze/value", &Buttons::grip);
            axis("thumbstick/x", &Buttons::x);
            axis("thumbstick/y", &Buttons::y);
        }
        return m;
    }();
    auto it = targets.find(id);
    if (it == targets.end()) return;
    std::lock_guard<std::mutex> lk(g_buttons_mutex);
    Buttons& b = g_buttons[it->second.hand];
    if (it->second.axis) {
        b.*it->second.axis = value.type == BUTTON_TYPE_SCALAR ? value.scalar : float(value.binary);
    } else {
        bool on = value.type == BUTTON_TYPE_BINARY ? value.binary != 0 : value.scalar > 0.5f;
        b.bits = uint16_t(on ? b.bits | it->second.bit : b.bits & ~it->second.bit);
    }
}

uint64_t Universe() {
    const uint64_t seen = g_universe;
    return seen ? seen : GetConfig().universe;
}

}

#else

namespace tracking_override {
bool Enabled() { return false; }
void Start() { }
void Stop() { }
bool Head(uint64_t, const FfiDeviceMotion&, FfiDeviceMotion*) { return false; }
void Send(const FfiDeviceMotion&, const FfiDeviceMotion*, const FfiDeviceMotion*) { }
void Button(uint64_t, const FfiButtonValue&) { }
uint64_t Universe() { return 0; }
}

#endif
