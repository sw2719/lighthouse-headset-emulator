// A made-up head movement, seen by the Quest (ahead, in its own space, noisy, 270 Hz) and by the tracker.
#include <cstdio>
#include <random>

#include "HeadPrediction.h"

using namespace emu;
using head_prediction::Exp;
using head_prediction::Log;

static double Angle(double t, double fast) { return 0.7 * std::sin(fast * t) + 0.25 * std::sin(2.3 * fast * t + 1); }
static Pose Head(double t, double fast) {
    const Q yaw = Exp({ 0, Angle(t, fast), 0 }), pitch = Exp({ 0.3 * Angle(t + 5, fast), 0, 0 });
    return { Normalized(Mul(yaw, pitch)), { 0.2 * std::sin(fast * t), 1.6 + 0.05 * std::sin(1.7 * fast * t), 0.1 * std::cos(fast * t) } };
}
static double Deg(Q a, Q b) { return 57.29577951308232 * Len(Log(Mul(a, Conj(b)))); }

int main() {
    int failed = 0;
    auto expect = [&](const char* what, double value, double limit) {
        const bool ok = value < limit;
        failed += !ok;
        std::printf("%s  %-58s %.3f (limit %.3f)\n", ok ? "PASS" : "FAIL", what, value, limit);
    };
    const double lead = 0.05, shown = 0.057, dt = 1 / 270.0;
    const Q space = Normalized(Mul(Exp({ 0, 0.64, 0 }), Exp({ 0.004, 0, -0.003 })));
    for (double fast : { 1.0, 3.0 }) {  // up to about 75 and 230 deg/s
        std::mt19937 rng(1);
        std::normal_distribution<double> noise(0, 1);
        auto shake = [&](double rad) { return Exp({ noise(rng) * rad, noise(rng) * rad, noise(rng) * rad }); };
        head_prediction::Measured measured;
        head_prediction::Between between;
        double off_deg = 0, off_mm = 0, turn = 0, edge = 0, edge_before = 0, wobble = 0, top = 0;
        for (int i = 0; i < 270 * 20; i++) {
            const double t = i * dt, h = 1e-4;
            const Pose now = Head(t, fast), next = Head(t + h, fast);
            const V3 w = Log(Mul(next.q, Conj(now.q))) * (1 / h), v = (next.p - now.p) * (1 / h);
            const Pose ahead { Normalized(Mul(shake(2e-5), Mul(Exp(w * lead), now.q))), now.p + v * lead };
            const Pose m = measured.Update(t, ahead, lead);
            const Q s = between.Update(t, Normalized(Mul(shake(5e-4), Mul(space, now.q))), m.q);
            const Q render = Mul(s, ahead.q);
            if (t < 1) continue;
            off_deg = std::fmax(off_deg, Deg(m.q, now.q));
            off_mm = std::fmax(off_mm, 1000 * Len(m.p - now.p));
            wobble = std::fmax(wobble, Deg(s, space));                       // a wrong picture, whatever the Quest does
            turn = std::fmax(turn, Deg(render, Mul(space, ahead.q)));
            const Q then = Mul(space, Head(t + shown, fast).q);              // where the head is when it is shown
            edge = std::fmax(edge, Deg(render, then));
            edge_before = std::fmax(edge_before, Deg(Mul(space, now.q), then));
            top = std::fmax(top, 57.3 * Len(w));
        }
        std::printf("-- turning at up to %.0f deg/s\n", top);
        expect("measured rotation recovered, deg", off_deg, 0.15);
        expect("measured position recovered, mm", off_mm, 0.5);
        expect("spaces: angle error, deg", wobble, 0.15);
        expect("picture against what the Quest assumes, deg", turn, 0.15);
        expect("black edge as a share of the one without prediction", edge / edge_before, 0.45);
        std::printf("      black edge at worst %.1f deg, %.1f without\n", edge, edge_before);
    }
    // Recentering the Quest: the picture must follow at once.
    head_prediction::Between b;
    b.Update(0, space, { 1, 0, 0, 0 });
    const Q recentered = Exp({ 0, 0.5, 0 });
    expect("after recentering, deg", Deg(Mul(b.Update(0.01, space, recentered), recentered), space), 0.001);
    return failed != 0;
}
