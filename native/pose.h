// The maths of the emulated headset: quaternions, rigid poses, and finding how a tracker sits on a head.
// Axes as in OpenVR: +x right, +y up, -z forward. No OpenVR types, so it can be tested on its own.
#pragma once
#include <cmath>

namespace emu {

struct V3 { double x = 0, y = 0, z = 0; };
struct Q { double w = 1, x = 0, y = 0, z = 0; };
struct Pose { Q q; V3 p; };

inline V3 operator+(V3 a, V3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline V3 operator-(V3 a, V3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline V3 operator*(V3 a, double s) { return {a.x * s, a.y * s, a.z * s}; }
inline V3 Cross(V3 a, V3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline double Dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline double Len(V3 a) { return std::sqrt(Dot(a, a)); }
inline Q Conj(Q q) { return {q.w, -q.x, -q.y, -q.z}; }
inline Q Mul(Q a, Q b) {
    return {a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z, a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
            a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x, a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w};
}
inline V3 Rot(Q q, V3 v) {
    V3 u{q.x, q.y, q.z}, t = Cross(u, v) * 2.0;
    return v + t * q.w + Cross(u, t);
}
inline Q Normalized(Q q) {
    double n = std::sqrt(q.w * q.w + q.x * q.x + q.y * q.y + q.z * q.z);
    return n < 1e-9 ? Q{} : Q{q.w / n, q.x / n, q.y / n, q.z / n};
}
inline Pose Compose(Pose a, Pose b) { return {Mul(a.q, b.q), a.p + Rot(a.q, b.p)}; }

// Row-major 3x3 rotation to quaternion.
inline Q FromMatrix(const double m[3][3]) {
    double t = m[0][0] + m[1][1] + m[2][2];
    if (t > 0) {
        double s = std::sqrt(t + 1.0) * 2;
        return Normalized({0.25 * s, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s});
    }
    if (m[0][0] > m[1][1] && m[0][0] > m[2][2]) {
        double s = std::sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2;
        return Normalized({(m[2][1] - m[1][2]) / s, 0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s});
    }
    if (m[1][1] > m[2][2]) {
        double s = std::sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2;
        return Normalized({(m[0][2] - m[2][0]) / s, (m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s});
    }
    double s = std::sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2;
    return Normalized({(m[1][0] - m[0][1]) / s, (m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s});
}

struct Motion {
    Pose pose;
    V3 velocity;          // m/s, room axes
    V3 angular_velocity;  // rad/s, room axes
};

// The headset, given its tracker and how the headset sits relative to the tracker.
inline Motion HeadFromTracker(const Motion& tracker, const Pose& mount) {
    Motion h;
    h.pose = Compose(tracker.pose, mount);
    h.angular_velocity = tracker.angular_velocity;
    h.velocity = tracker.velocity + Cross(tracker.angular_velocity, Rot(tracker.pose.q, mount.p));
    return h;
}

inline double AngleDeg(Q a, Q b) {
    Q d = Mul(Conj(a), b);
    return 2 * std::atan2(std::sqrt(d.x * d.x + d.y * d.y + d.z * d.z), std::fabs(d.w)) * 57.29577951308232;
}

// How the head sits relative to a tracker fixed to it in any orientation. `level` is the tracker while the wearer
// looks straight ahead, `down` while they look down. The turn between the two is about the head's right axis,
// and "straight ahead" makes the head level, which gives all three axes. False when the turn wasn't a clean nod.
inline bool SolveMountRotation(Q level, Q down, Q* mount) {
    Q d = Mul(down, Conj(level));  // turn in room axes
    if (d.w < 0) d = {-d.w, -d.x, -d.y, -d.z};
    V3 axis{d.x, d.y, d.z};
    double n = Len(axis);
    if (2 * std::atan2(n, d.w) < 0.26) return false;  // under 15 degrees
    axis = axis * (1 / n);
    if (std::fabs(axis.y) > 0.35) return false;  // mostly turned sideways, not nodded
    // Looking down turns about -right (right-hand rule).
    V3 right{-axis.x, 0, -axis.z};
    right = right * (1 / Len(right));
    V3 up{0, 1, 0}, back = Cross(right, up);
    double m[3][3] = {{right.x, up.x, back.x}, {right.y, up.y, back.y}, {right.z, up.z, back.z}};
    *mount = Normalized(Mul(Conj(level), FromMatrix(m)));
    return true;
}

}  // namespace emu
