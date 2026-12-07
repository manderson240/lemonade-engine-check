"""Whole chip power from the amdgpu sensor, integrated into joules per check.

On a Ryzen AI APU such as Strix Halo, amdgpu's power1_average reports socket
power: CPU, iGPU and NPU together. It is readable without root, unlike RAPL.
Energy is only attributed when checks run one at a time.
"""

from __future__ import annotations

import glob
import threading
import time
from pathlib import Path


def find_sensor() -> Path | None:
    for p in sorted(glob.glob("/sys/class/drm/card*/device/hwmon/hwmon*/power1_average")):
        path = Path(p)
        try:
            int(path.read_text())
            return path
        except (OSError, ValueError):
            continue
    return None


class PowerSampler:
    """Samples watts in a background thread; measure() returns joules for a window."""

    def __init__(self, interval_s: float = 0.1):
        self.sensor = find_sensor()
        self.interval = interval_s
        self._samples: list[tuple[float, float]] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @property
    def available(self) -> bool:
        return self.sensor is not None

    def __enter__(self):
        if self.sensor:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _loop(self):
        sensor = self.sensor
        if sensor is None:
            return
        while not self._stop.is_set():
            try:
                watts = int(sensor.read_text()) / 1e6
            except (OSError, ValueError):
                watts = None
            if watts is not None:
                with self._lock:
                    self._samples.append((time.monotonic(), watts))
                    if len(self._samples) > 200_000:
                        del self._samples[:100_000]
            self._stop.wait(self.interval)

    def window(self, t0: float, t1: float) -> dict:
        """Average watts and joules between two time.monotonic() stamps."""
        with self._lock:
            pts = [w for t, w in self._samples if t0 <= t <= t1]
        if not pts:
            return {}
        avg = sum(pts) / len(pts)
        return {"avg_w": round(avg, 1), "joules": round(avg * (t1 - t0), 1)}
