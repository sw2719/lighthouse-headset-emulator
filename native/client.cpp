// Asks the running SteamVR as an application would. Used by emulator/steamvr.py.
//   steamvr_client log SYSTEM SECONDS    every pose of the devices of a tracking system (* for all), as it happens, one
//                                        JSON line each: [time, serial, valid, result, connected, x, y, z, qw, qx, qy, qz]
//                                        time in s on the QueryPerformanceCounter clock
//   steamvr_client devices               every device
//   steamvr_client roominfo              whether SteamVR has a room here (state 1), its play area, and whether the
//                                        dashboard is open
// Loads SteamVR's own openvr_api.dll (path in OPENVR_API_DLL), so no import library is needed.
#define OPENVR_BUILD_STATIC
#include <windows.h>
#include <timeapi.h>

#include <cstdio>
#include <cstdlib>
#include <string>
#include <utility>
#include <vector>

#include <openvr.h>

#include "pose.h"

static HMODULE g_dll;
template <class F> static F Import(const char* name) { return reinterpret_cast<F>(reinterpret_cast<void*>(GetProcAddress(g_dll, name))); }
namespace vr {
uint32_t VR_CALLTYPE VR_InitInternal2(EVRInitError* e, EVRApplicationType t, const char* s) { return Import<uint32_t (*)(EVRInitError*, EVRApplicationType, const char*)>("VR_InitInternal2")(e, t, s); }
void VR_CALLTYPE VR_ShutdownInternal() { Import<void (*)()>("VR_ShutdownInternal")(); }
void* VR_CALLTYPE VR_GetGenericInterface(const char* v, EVRInitError* e) { return Import<void* (*)(const char*, EVRInitError*)>("VR_GetGenericInterface")(v, e); }
bool VR_CALLTYPE VR_IsInterfaceVersionValid(const char* v) { return Import<bool (*)(const char*)>("VR_IsInterfaceVersionValid")(v); }
uint32_t VR_CALLTYPE VR_GetInitToken() { return Import<uint32_t (*)()>("VR_GetInitToken")(); }
const char* VR_CALLTYPE VR_GetVRInitErrorAsEnglishDescription(EVRInitError e) { return Import<const char* (*)(EVRInitError)>("VR_GetVRInitErrorAsEnglishDescription")(e); }
}  // namespace vr

using namespace vr;

static emu::Pose FromVr(const HmdMatrix34_t& m) {
    double r[3][3];
    for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) r[i][j] = m.m[i][j];
    return {emu::FromMatrix(r), {m.m[0][3], m.m[1][3], m.m[2][3]}};
}
static std::string Serial(uint32_t i) {
    char b[128] = {};
    VRSystem()->GetStringTrackedDeviceProperty(i, Prop_SerialNumber_String, b, sizeof(b));
    return b;
}
static double Seconds() {
    LARGE_INTEGER f, c;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&c);
    return double(c.QuadPart) / double(f.QuadPart);
}
static std::string Prop(uint32_t i, ETrackedDeviceProperty p) {
    char b[256] = {};
    VRSystem()->GetStringTrackedDeviceProperty(i, p, b, sizeof(b));
    return b;
}
static int LogPoses(const std::string& system, double seconds) {
    std::vector<std::pair<uint32_t, std::string>> devices;
    for (uint32_t i = 0; i < k_unMaxTrackedDeviceCount; i++)
        if (VRSystem()->GetTrackedDeviceClass(i) != TrackedDeviceClass_Invalid && (system == "*" || Prop(i, Prop_TrackingSystemName_String) == system))
            devices.push_back({i, Serial(i)});
    std::string out;
    double shown = Seconds();
    for (double end = Seconds() + seconds; Seconds() < end; Sleep(3)) {
        TrackedDevicePose_t p[k_unMaxTrackedDeviceCount];
        double before = Seconds();
        VRSystem()->GetDeviceToAbsoluteTrackingPose(TrackingUniverseRawAndUncalibrated, 0, p, k_unMaxTrackedDeviceCount);
        double t = (before + Seconds()) / 2;
        for (auto& [i, serial] : devices) {
            auto m = FromVr(p[i].mDeviceToAbsoluteTracking);
            char b[400];
            std::snprintf(b, sizeof(b), "[%.7f,\"%s\",%d,%d,%d,%.6f,%.6f,%.6f,%.7f,%.7f,%.7f,%.7f]\n", t, serial.c_str(), int(p[i].bPoseIsValid),
                          int(p[i].eTrackingResult), int(p[i].bDeviceIsConnected), m.p.x, m.p.y, m.p.z, m.q.w, m.q.x, m.q.y, m.q.z);
            out += b;
        }
        if (Seconds() - shown > 0.1) {  // whoever reads this follows along
            std::fputs(out.c_str(), stdout);
            std::fflush(stdout);
            out.clear();
            shown = Seconds();
        }
    }
    std::fputs(out.c_str(), stdout);
    return devices.empty();
}
static int Devices() {
    for (uint32_t i = 0; i < k_unMaxTrackedDeviceCount; i++) {
        auto cls = VRSystem()->GetTrackedDeviceClass(i);
        if (cls == TrackedDeviceClass_Invalid) continue;
        std::printf("{\"serial\":\"%s\",\"class\":%d,\"connected\":%s,\"system\":\"%s\"}\n", Serial(i).c_str(), int(cls),
                    VRSystem()->IsTrackedDeviceConnected(i) ? "true" : "false", Prop(i, Prop_TrackingSystemName_String).c_str());
    }
    return 0;
}
static int RoomInfo() {
    float w = 0, d = 0;
    int state = int(VRChaperone()->GetCalibrationState());
    bool sized = VRChaperone()->GetPlayAreaSize(&w, &d);
    std::printf("{\"ok\":true,\"state\":%d,\"width\":%.2f,\"depth\":%.2f,\"dashboard\":%s}\n", state, sized ? w : 0, sized ? d : 0,
                VROverlay()->IsDashboardVisible() ? "true" : "false");
    return 0;
}

int main(int argc, char** argv) {
    timeBeginPeriod(1);  // or Sleep(3) can take 16 ms
    char path[1024];
    size_t n = 0;
    getenv_s(&n, path, "OPENVR_API_DLL");
    g_dll = n ? LoadLibraryA(path) : nullptr;
    if (!g_dll || argc < 2) { std::printf("{\"ok\":false,\"error\":\"run this through emulator/steamvr.py\"}\n"); return 2; }
    EVRInitError e = VRInitError_None;
    VR_Init(&e, VRApplication_Background);
    if (e != VRInitError_None) { std::printf("{\"ok\":false,\"error\":\"%s\"}\n", VR_GetVRInitErrorAsEnglishDescription(e)); return 1; }
    const std::string cmd = argv[1];
    int r = cmd == "log" ? LogPoses(argc > 2 ? argv[2] : "*", argc > 3 ? std::atof(argv[3]) : 5) : cmd == "devices" ? Devices() : cmd == "roominfo" ? RoomInfo() : 2;
    VR_Shutdown();
    return r;
}
