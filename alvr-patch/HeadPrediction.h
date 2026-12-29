// The Quest app sends the headset where it will be: the pose it measured, carried forward in a straight line for a
// fixed time (ALVR's max_prediction_ms), stamped with the time of measuring. These two undo that, and use it.
#pragma once
#include <cmath>

#include "pose.h"

namespace head_prediction {

inline emu::V3 Log(emu::Q q) {
    if (q.w < 0) q = { -q.w, -q.x, -q.y, -q.z };
    const emu::V3 v { q.x, q.y, q.z };
    const double s = emu::Len(v);
    return v * (s > 1e-9 ? 2 * std::atan2(s, q.w) / s : 2.0);
}
inline emu::Q Exp(emu::V3 r) {
    const double a = emu::Len(r), k = a > 1e-9 ? std::sin(a / 2) / a : 0.5;
    return emu::Normalized({ std::cos(a / 2), r.x * k, r.y * k, r.z * k });
}

// The pose as measured, from the poses carried forward by `lead`: x + lead * x' put through a low pass with the time
// constant `lead` is x again. No speeds needed, which the app doesn't send for the headset.
class Measured {
public:
    emu::Pose Update(double t, const emu::Pose& ahead, double lead) {
        const double dt = t - t_;
        if (lead <= 0 || !running_ || dt > 0.1 || dt < 0) {
            running_ = true;
            out_ = ahead;
        } else if (dt > 0) {
            // Exact for an input that runs straight from the last one to this one.
            const double e = std::exp(-dt / lead), m = (1 - e) * lead / dt, now = 1 - m, before = m - e;
            const emu::Q back = emu::Conj(out_.q);
            const emu::V3 turn = Log(emu::Mul(ahead.q, back)) * now + Log(emu::Mul(last_.q, back)) * before;
            out_.p = out_.p + (ahead.p - out_.p) * now + (last_.p - out_.p) * before;
            out_.q = emu::Normalized(emu::Mul(Exp(turn), out_.q));
        }
        t_ = t;
        last_ = ahead;
        return out_;
    }

private:
    bool running_ = false;
    double t_ = 0;
    emu::Pose out_, last_;
};

// How the Quest's space is turned against Lighthouse space, from both views of the headset at the same moment. It
// hardly changes, so it is smoothed: what is left of the noise would shake the whole picture.
class Between {
public:
    emu::Q Update(double t, emu::Q lighthouse, emu::Q quest) {
        const emu::Q seen = emu::Normalized(emu::Mul(lighthouse, emu::Conj(quest)));
        const double dt = t - t_;
        const emu::V3 off = Log(emu::Mul(seen, emu::Conj(q_)));
        if (!running_ || dt > 0.5 || dt < 0 || emu::Len(off) > 0.05) {  // 3 degrees: the Quest was recentered
            running_ = true;
            q_ = seen;
        } else {
            q_ = emu::Normalized(emu::Mul(Exp(off * (1 - std::exp(-dt / 0.3))), q_));
        }
        t_ = t;
        return q_;
    }

private:
    bool running_ = false;
    double t_ = 0;
    emu::Q q_ { 1, 0, 0, 0 };
};

}
