"""Two recordings of one movement: how far apart in time they are, and how the two devices sit on each other.

Two devices fixed to each other, each tracked in a space of its own: finds the space offset W and the mounting offset Y in
tracker = W * head * Y  by least squares. Poses are [time, x, y, z, qw, qx, qy, qz]; rows as steamvr_client prints them,
[time, serial, valid, result, connected, x, y, z, qw, qx, qy, qz]."""
import numpy as np


def matrices(q):
    w, x, y, z = (q / np.linalg.norm(q, axis=1, keepdims=True)).T
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
                     np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
                     np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1)], -2)


def nearest_rotation(m):
    u, _, vt = np.linalg.svd(m)
    return u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt


def vector(r):
    angle = np.arccos(np.clip((np.trace(r, axis1=-2, axis2=-1) - 1) / 2, -1, 1))
    axis = np.stack([r[..., 2, 1] - r[..., 1, 2], r[..., 0, 2] - r[..., 2, 0], r[..., 1, 0] - r[..., 0, 1]], -1)
    return axis * (angle / np.maximum(2 * np.sin(angle), 1e-9))[..., None]


def solve(tracker, head):
    """(W rotation, W translation, Y rotation, Y translation) from matching rows."""
    a, b, pa, pb = matrices(tracker[:, 4:]), matrices(head[:, 4:]), tracker[:, 1:4], head[:, 1:4]
    # Turns seen in both spaces are the same turn about axes that differ by W.
    n = len(a)
    i = np.concatenate([np.arange(0, n - s, 3) for s in (n // 40 + 1, n // 15 + 1, n // 6 + 1)])
    j = np.concatenate([np.arange(0, n - s, 3) + s for s in (n // 40 + 1, n // 15 + 1, n // 6 + 1)])
    va, vb = vector(a[j] @ a[i].transpose(0, 2, 1)), vector(b[j] @ b[i].transpose(0, 2, 1))
    ok = (np.linalg.norm(va, axis=1) > 0.2) & (np.linalg.norm(va, axis=1) < 2.6)
    w = nearest_rotation(va[ok].T @ vb[ok])
    for _ in range(30):  # settle both rotations against each other
        y = nearest_rotation(((w @ b).transpose(0, 2, 1) @ a).sum(0))
        w = nearest_rotation((a @ (b @ y).transpose(0, 2, 1)).sum(0))
    # pa = W pb + tw + (W Rb) ty
    m = np.concatenate([np.tile(np.eye(3), (n, 1, 1)), w @ b], -1).reshape(-1, 6)
    x = np.linalg.lstsq(m, (pa - pb @ w.T).reshape(-1), rcond=None)[0]
    return w, x[:3], y, x[3:]


def residuals(tracker, head, fit):
    """(mm, degrees) for every row."""
    w, tw, y, ty = fit
    a, b = matrices(tracker[:, 4:]), matrices(head[:, 4:])
    mm = 1000 * np.linalg.norm(tracker[:, 1:4] - (head[:, 1:4] @ w.T + tw + (w @ b) @ ty), axis=1)
    return mm, np.degrees(np.linalg.norm(vector(a.transpose(0, 2, 1) @ (w @ b @ y)), axis=1))


def turning_speed(rows, times, span=0.02):
    """Angular speed (deg/s) at the given times. It doesn't depend on the space or on how a device is held, so two
    devices fixed to each other have the same one."""
    t = np.array([r[0] for r in rows])
    q = np.array([r[8:12] for r in rows])
    a, b = np.searchsorted(t, times - span / 2), np.searchsorted(t, times + span / 2)
    a, b = np.clip(a, 0, len(t) - 1), np.clip(b, 0, len(t) - 1)
    dot = np.clip(np.abs(np.sum(q[a] * q[b], axis=1)), 0, 1)
    return np.degrees(2 * np.arccos(dot)) / np.maximum(t[b] - t[a], 1e-3)


def find_delay(reference, device):
    """(how much later the device is in s, how well the two agree from -1 to 1)."""
    lo = max(reference[0][0], device[0][0]) + 0.2
    hi = min(reference[-1][0], device[-1][0]) - 0.2
    times = np.arange(lo, hi, 0.002)
    ref = turning_speed(reference, times)
    lags = np.arange(-0.1, 0.1501, 0.001)
    fit = [np.corrcoef(ref, turning_speed(device, times + lag))[0, 1] for lag in lags]
    i = int(np.argmax(fit))
    lag = lags[i]
    if 0 < i < len(lags) - 1:  # the top of the parabola through the best three
        l, m, r = fit[i - 1:i + 2]
        lag += 0.001 * 0.5 * (l - r) / (l - 2 * m + r)
    return float(lag), float(fit[i])


def axes_turned(rows):
    """How far (deg, one sigma) the recording turned about its three main axes, most first. With only one, height and
    heading of the fit are anybody's guess; the second one needs 10 or so."""
    r = matrices(np.asarray(rows)[:, 4:])
    return np.sort(np.degrees(np.sqrt(np.maximum(np.linalg.eigvalsh(np.cov(vector(r @ r[0].T).T)), 0))))[::-1]


def quaternion(m):
    """w, x, y, z of a rotation matrix."""
    k = np.array([[m[0, 0] - m[1, 1] - m[2, 2], 0, 0, 0], [m[0, 1] + m[1, 0], m[1, 1] - m[0, 0] - m[2, 2], 0, 0],
                  [m[0, 2] + m[2, 0], m[1, 2] + m[2, 1], m[2, 2] - m[0, 0] - m[1, 1], 0],
                  [m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1], m[0, 0] + m[1, 1] + m[2, 2]]]) / 3
    v = np.linalg.eigh(k)[1][:, -1]
    q = np.array([v[3], v[0], v[1], v[2]])
    return q if q[0] >= 0 else -q


def mount_from(tracker, head):
    """The headset in the tracker's axes, from both turned together: (quaternion, position, mm left, degrees left)."""
    fit = solve(tracker, head)
    mm, deg = residuals(tracker, head, fit)
    y, ty = fit[2], fit[3]  # tracker = space * head * (y, ty)
    return quaternion(y.T), -y.T @ ty, float(np.median(mm)), float(np.median(deg))


def at(times, rows):
    """Rows of another recording, moved to these times (the nearest row before and after, blended)."""
    d = np.array([[r[0], *r[5:]] for r in rows], float)
    for i in range(1, len(d)):  # a quaternion and its opposite are the same rotation
        if d[i, 4:] @ d[i - 1, 4:] < 0:
            d[i, 4:] *= -1
    out = np.stack([np.interp(times, d[:, 0], d[:, k]) for k in range(1, 8)], 1)
    out[:, 3:] /= np.linalg.norm(out[:, 3:], axis=1)[:, None]
    return [[t, rows[0][1], True, 200, True, *map(float, v)] for t, v in zip(times, out)]
