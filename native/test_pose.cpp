#include <cstdio>
#include <initializer_list>

#include "pose.h"
using namespace emu;

static int failures = 0;
#define EXPECT(c) do { if (!(c)) { std::printf("FAILED line %d: %s\n", __LINE__, #c); failures++; } } while (0)

static Q Axis(V3 a, double deg) {
    double h = deg / 114.59155902616465, s = std::sin(h) / Len(a);
    return {std::cos(h), a.x * s, a.y * s, a.z * s};
}

int main() {
    // A tracker stuck on in an awkward orientation; the wearer faces an arbitrary way and nods.
    Q mount_true = Mul(Axis({1, 0, 0}, 73), Mul(Axis({0, 1, 0}, -140), Axis({0, 0, 1}, 25)));
    for (double heading : {0.0, 35.0, 170.0, -100.0}) {
        Q head = Axis({0, 1, 0}, heading);
        Q level = Mul(head, Conj(mount_true)), down = Mul(Mul(head, Axis({1, 0, 0}, -35)), Conj(mount_true));
        Q got;
        EXPECT(SolveMountRotation(level, down, &got));
        EXPECT(AngleDeg(got, mount_true) < 1e-6);
        // Looking up instead must come out turned by 180 degrees, not silently half right.
        Q up = Mul(Mul(head, Axis({1, 0, 0}, 35)), Conj(mount_true));
        EXPECT(SolveMountRotation(level, up, &got));
        EXPECT(std::fabs(AngleDeg(got, mount_true) - 180) < 1e-6);
        // Too small a nod, and shaking the head, are refused.
        EXPECT(!SolveMountRotation(level, Mul(Mul(head, Axis({1, 0, 0}, -8)), Conj(mount_true)), &got));
        EXPECT(!SolveMountRotation(level, Mul(Mul(head, Axis({0, 1, 0}, 40)), Conj(mount_true)), &got));
    }

    // Velocity of a head 10 cm from its tracker, against numerical differentiation.
    Pose mount{mount_true, {0.02, -0.10, 0.05}};
    auto at = [](double t) { return Pose{Mul(Axis({0.3, 1, 0.2}, 80 * t), Axis({1, 0, 0}, 20)), {0.5 * t, 1.5, -0.3 * t}}; };
    V3 axis{0.3, 1, 0.2};
    Motion tracker{at(0.4), {0.5, 0, -0.3}, axis * (80 / 57.29577951308232 / Len(axis))};
    Motion head = HeadFromTracker(tracker, mount);
    double e = 1e-5;
    V3 numeric = (Compose(at(0.4 + e), mount).p - Compose(at(0.4 - e), mount).p) * (1 / (2 * e));
    EXPECT(Len(numeric - head.velocity) < 1e-6);

    // Matrix to quaternion through every branch.
    for (Q q : {Axis({1, 2, 3}, 10), Axis({1, 0, 0}, 179), Axis({0, 1, 0}, 179), Axis({0, 0, 1}, 179)}) {
        V3 x = Rot(q, {1, 0, 0}), y = Rot(q, {0, 1, 0}), z = Rot(q, {0, 0, 1});
        double m[3][3] = {{x.x, y.x, z.x}, {x.y, y.y, z.y}, {x.z, y.z, z.z}};
        EXPECT(AngleDeg(FromMatrix(m), q) < 1e-6);
    }
    std::printf(failures ? "%d failures\n" : "all pose tests passed\n", failures);
    return failures != 0;
}
