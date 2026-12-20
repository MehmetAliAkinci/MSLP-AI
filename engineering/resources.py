"""Resource supervision with hysteresis. The user's own workload always wins."""
import shutil
import time

ORDER = ("wait", "rules", "0.6", "1.7")
MIN_FREE_MB = 2048


class Governor:
    """Step down at once, step up only after readings have stayed better for hold_s."""

    def __init__(self, read, policy, folder=None, hold_s=30, clock=time.monotonic):
        self.read, self.policy, self.folder, self.hold_s, self.clock = read, policy, folder, hold_s, clock
        self.current, self.better_since, self.last, self.changes = None, None, None, 0

    def tier(self):
        self.last = self.read()
        seen, now = self.policy(self.last), self.clock()
        if self.current is None or ORDER.index(seen) <= ORDER.index(self.current):
            self.changes += self.current not in (None, seen)
            self.current, self.better_since = seen, None
        elif self.better_since is None:
            self.better_since = now
        elif now - self.better_since >= self.hold_s:
            self.current, self.better_since = seen, None
            self.changes += 1
        return self.current

    def disk_ok(self):
        return self.folder is None or shutil.disk_usage(self.folder).free >= MIN_FREE_MB * 2 ** 20

    def snapshot(self):
        ram, temp, cpu = self.last or (None, None, None)
        return {"tier": self.current, "ram_mib": ram, "temp_c": temp, "cpu_pct": cpu, "changes": self.changes, "disk_ok": self.disk_ok()}
