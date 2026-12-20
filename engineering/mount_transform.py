"""Sensor frame to body frame for the IMU. A mount is a signed axis mapping that must be a proper rotation.

Body frame, as in the K1 geometry of ROADMAP.md (left wheel locked, turn centre at +y): x forward,
y left, z up. A positive z rate is a left turn, counter-clockwise seen from above. Which sensor axis
points forward, left and up depends on how the board is mounted. It is never assumed here: the
mapping must be given, and only the turn checks in imu_calibration mark the yaw axis as verified.
"""
from dataclasses import dataclass
import math

BODY_FRAME = "x forward, y left, z up; positive z rate = left turn (counter-clockwise from above)"
AXES = ("x", "y", "z")


class MountError(ValueError):
    """The mapping is not a right-handed rotation. `problems` lists every reason."""

    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = tuple(problems)


def parse_axes(spec):
    """'+y,-x,+z' or ('+y', '-x', '+z'): the signed sensor axis that points along body x, y and z."""
    parts = [str(p).strip().lower() for p in (spec.split(",") if isinstance(spec, str) else spec)]
    if len(parts) != 3:
        raise MountError([f"expected 3 signed axes for body x, y, z, got {len(parts)}"])
    bad = [f"body {b}: {p!r} is not a signed sensor axis such as +x or -z"
           for b, p in zip(AXES, parts) if len(p) != 2 or p[0] not in "+-" or p[1] not in AXES]
    if bad:
        raise MountError(bad)
    return tuple(parts)


def determinant(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def rotation_problems(m, tol=1e-6):
    """Empty when m is a proper right-handed rotation: 3x3, finite, orthonormal rows, determinant +1."""
    if len(m) != 3 or any(len(row) != 3 for row in m):
        return ["matrix is not 3x3"]
    if not all(math.isfinite(v) for row in m for v in row):
        return ["matrix has non-finite entries"]
    problems = []
    for i in range(3):
        for j in range(i, 3):
            dot, want = math.fsum(a * b for a, b in zip(m[i], m[j])), 1.0 if i == j else 0.0
            if abs(dot - want) > tol:
                problems.append(f"body {AXES[i]} has length {math.sqrt(abs(dot)):.6g}" if i == j
                                else f"body {AXES[i]} and {AXES[j]} are not perpendicular")
    d = determinant(m)
    if not problems and abs(d - 1) > tol:
        problems.append("left-handed mapping (determinant -1): a mirror image is not a physical mount" if d < 0
                        else f"determinant {d:.6g}, not +1")
    return problems


@dataclass(frozen=True)
class Mount:
    """Signed axis mapping, validated on creation. body = matrix @ sensor."""
    axes: tuple

    def __post_init__(self):
        axes = parse_axes(self.axes)
        object.__setattr__(self, "axes", axes)
        used = [p[1] for p in axes]
        problems = [f"sensor axis {a} is used for more than one body axis" for a in AXES if used.count(a) > 1]
        problems += [] if problems else rotation_problems(self.matrix)
        if problems:
            raise MountError(problems)

    @property
    def matrix(self):
        return tuple(tuple((1.0 if p[0] == "+" else -1.0) if p[1] == a else 0.0 for a in AXES) for p in self.axes)

    def to_body(self, vector):
        """A sensor-frame vector in the body frame. Units are unchanged."""
        return tuple(math.fsum(r * v for r, v in zip(row, vector)) for row in self.matrix)

    def __str__(self):
        return ",".join(self.axes)


def mount(spec):
    """Mount from '+y,-x,+z' or a sequence of three signed axes. Raises MountError with every reason."""
    return spec if isinstance(spec, Mount) else Mount(spec)


def dps_to_rad_s(value):
    """deg/s to rad/s for a number or a vector."""
    return math.radians(value) if isinstance(value, (int, float)) else tuple(math.radians(v) for v in value)


def rad_s_to_dps(value):
    """rad/s to deg/s for a number or a vector."""
    return math.degrees(value) if isinstance(value, (int, float)) else tuple(math.degrees(v) for v in value)
