"""Recording session: read the radar, stamp each measurement, write CSV files.

Spec: vitals-recording. Each session produces two files that share the
session start time in their names::

    recordings/20261206-213000_phases.csv     ~20 rows per second
        timestamp,total,breath,heart
        1765053000.050,0.8123,0.441,0.02131

    recordings/20261206-213000_vitals.csv     a few rows per second
        timestamp,metric,value
        1765053061.512,breath_rate,14
        1765053061.530,heart_rate,71
        1765053062.010,distance,62.5

Why two files: the waveform samples (phases) and the computed values
(rates, distance) arrive in separate frames at different rates, so their
timestamps never line up. ``vitals.csv`` uses a "long" format
(``metric,value``) because each frame carries only one metric. Wide columns
would leave most cells empty.

Timestamps: the module sends no time information, so each row gets the time
the bytes were read on the Pi, as Unix epoch seconds with milliseconds. They
are computed from a *monotonic* clock anchored to the wall-clock time at
session start. The Raspberry Pi has no real-time clock, and NTP often steps
the system clock shortly after boot. With plain ``time.time()``, timestamps
could then jump backwards in the middle of a recording.
"""

from __future__ import annotations

import csv
import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import IO, Callable, Optional

from .protocol import (
    TYPE_NAMES,
    BreathRate,
    DecoderStats,
    Distance,
    FrameDecoder,
    HeartRate,
    Measurement,
    PhaseSample,
)

#: Flush buffered rows to disk this often (seconds). A power loss then
#: costs at most about this much data. Flushing after every row would wear
#: the SD card for no real benefit.
FLUSH_INTERVAL = 1.0

#: Print a status line this often (seconds).
STATUS_INTERVAL = 5.0

#: Warn if no valid frame has arrived after this many seconds.
NO_DATA_WARNING_AFTER = 10.0

#: Bytes requested per read. The read returns earlier, with whatever arrived
#: before the port timeout.
READ_SIZE = 4096

NO_DATA_HINTS = """\
WARNING: no valid frame received after {seconds:.0f} s. Likely causes:
  - wrong baud rate        -> run: ld6002-probe detect
  - wiring                 -> module TX0 (pin 7) to Pi RXD (GPIO15, header pin 10), common GND
  - P19 not pulled low     -> module boots into its bootloader and stays silent
  - power                  -> LDO 3.3 V, >= 1 A, low ripple; see README"""


class SessionClock:
    """Wall-clock timestamps that never go backwards.

    ``now()`` returns ``t0_wall + (monotonic() - t0_mono)``, rounded to
    milliseconds. *wall* and *mono* can be replaced in tests.
    """

    def __init__(
        self,
        wall: Callable[[], float] = time.time,
        mono: Callable[[], float] = time.monotonic,
    ) -> None:
        self._mono = mono
        self.t0_wall = wall()
        self.t0_mono = mono()

    def elapsed(self) -> float:
        """Seconds since the session started."""
        return self._mono() - self.t0_mono

    def now(self) -> float:
        """Current timestamp: Unix epoch seconds, ms resolution."""
        return round(self.t0_wall + self.elapsed(), 3)


def _fmt(value: float) -> str:
    """Format a float32 value without false precision.

    float32 has about 7 significant digits. Without this, 0.1 would be written
    as 0.10000000149011612.
    """
    return f"{value:.7g}"


class SessionWriter:
    """Owns the two CSV files of one session."""

    PHASE_HEADER = ("timestamp", "total", "breath", "heart")
    VITALS_HEADER = ("timestamp", "metric", "value")

    def __init__(self, out_dir: str, start_wall: float) -> None:
        os.makedirs(out_dir, exist_ok=True)
        prefix = time.strftime("%Y%m%d-%H%M%S", time.localtime(start_wall))
        self.phases_path = os.path.join(out_dir, f"{prefix}_phases.csv")
        self.vitals_path = os.path.join(out_dir, f"{prefix}_vitals.csv")
        # newline="" is what the csv module requires. We choose plain "\n" line
        # ends (csv defaults to "\r\n"), as usual for files on Linux.
        self._phases_file = open(self.phases_path, "w", newline="", encoding="utf-8")
        self._vitals_file = open(self.vitals_path, "w", newline="", encoding="utf-8")
        self._phases = csv.writer(self._phases_file, lineterminator="\n")
        self._vitals = csv.writer(self._vitals_file, lineterminator="\n")
        self._phases.writerow(self.PHASE_HEADER)
        self._vitals.writerow(self.VITALS_HEADER)

    def write(self, timestamp: float, m: Measurement) -> None:
        """Append one measurement to the right file."""
        ts = f"{timestamp:.3f}"
        if isinstance(m, PhaseSample):
            self._phases.writerow((ts, _fmt(m.total), _fmt(m.breath), _fmt(m.heart)))
        elif isinstance(m, BreathRate):
            self._vitals.writerow((ts, "breath_rate", _fmt(m.bpm)))
        elif isinstance(m, HeartRate):
            self._vitals.writerow((ts, "heart_rate", _fmt(m.bpm)))
        elif isinstance(m, Distance):
            # Without a valid target the distance value is meaningless: skip it.
            if m.valid:
                self._vitals.writerow((ts, "distance", _fmt(m.distance)))

    def flush(self) -> None:
        """Push buffered rows to the operating system."""
        self._phases_file.flush()
        self._vitals_file.flush()

    def close(self) -> None:
        self._phases_file.close()
        self._vitals_file.close()


@dataclass
class SessionSummary:
    """What a finished session produced."""

    phases_path: str
    vitals_path: str
    duration: float
    stats: DecoderStats


class _Latest:
    """The latest value of each vital, for the status line."""

    def __init__(self) -> None:
        self.heart: Optional[float] = None
        self.breath: Optional[float] = None
        self.distance: Optional[float] = None

    def update(self, m: Measurement) -> None:
        if isinstance(m, HeartRate):
            self.heart = m.bpm
        elif isinstance(m, BreathRate):
            self.breath = m.bpm
        elif isinstance(m, Distance) and m.valid:
            self.distance = m.distance


def _v(value: Optional[float], spec: str = ".1f") -> str:
    return "--" if value is None else format(value, spec)


def record(
    port,
    out_dir: str,
    duration: Optional[float] = None,
    stop: Optional[threading.Event] = None,
    out: IO[str] = sys.stdout,
    clock: Optional[SessionClock] = None,
) -> SessionSummary:
    """Record from *port* until *duration* seconds have passed or *stop* is set.

    *port* is anything with ``read(size) -> bytes`` that returns after a short
    timeout, for example the object from :func:`ld6002.serial_io.open_port`.
    The function only reads; it never sends anything to the module.
    Both files are flushed and closed in every case, including exceptions.
    """
    stop = stop or threading.Event()
    clock = clock or SessionClock()
    decoder = FrameDecoder()
    writer = SessionWriter(out_dir, clock.t0_wall)
    latest = _Latest()
    phase_count = 0
    last_flush = last_status = 0.0
    warned = False

    out.write(f"Recording to {writer.phases_path}\n         and {writer.vitals_path}\n")
    if duration is not None:
        out.write(f"Duration: {duration:g} s. ")
    out.write("Press Ctrl+C to stop. Vitals appear after about 1 min of settling.\n")
    try:
        while not stop.is_set():
            elapsed = clock.elapsed()
            if duration is not None and elapsed >= duration:
                break

            chunk = port.read(READ_SIZE)
            if chunk:
                # All frames completed by this chunk share one timestamp: the
                # time it was read. With the short port timeout, that is within
                # a few tens of ms of the true arrival time.
                timestamp = clock.now()
                for m in decoder.feed(chunk):
                    writer.write(timestamp, m)
                    latest.update(m)
                    if isinstance(m, PhaseSample):
                        phase_count += 1

            elapsed = clock.elapsed()
            if elapsed - last_flush >= FLUSH_INTERVAL:
                writer.flush()
                last_flush = elapsed
            if elapsed - last_status >= STATUS_INTERVAL:
                last_status = elapsed
                out.write(
                    f"[{elapsed:6.0f} s] HR {_v(latest.heart)} bpm | BR {_v(latest.breath)} /min"
                    f" | dist {_v(latest.distance, '.4g')} | phases {phase_count}"
                    f" | errors {decoder.stats.total_errors}\n"
                )
                out.flush()
            if not warned and elapsed >= NO_DATA_WARNING_AFTER and decoder.stats.total_valid == 0:
                warned = True
                out.write(NO_DATA_HINTS.format(seconds=elapsed) + "\n")
    finally:
        writer.flush()
        writer.close()

    summary = SessionSummary(writer.phases_path, writer.vitals_path, clock.elapsed(), decoder.stats)
    print_summary(summary, out)
    return summary


def print_summary(summary: SessionSummary, out: IO[str]) -> None:
    """Print frame counts per type, decoding errors and the files written."""
    stats = summary.stats
    out.write(f"\nSession finished after {summary.duration:.1f} s.\nFrames:\n")
    if not stats.valid_frames:
        out.write("  (no valid frames)\n")
    for frame_type, count in sorted(stats.valid_frames.items()):
        out.write(f"  {TYPE_NAMES[frame_type]:<12} {count:8d}\n")
    for frame_type, count in sorted(stats.unknown_frames.items()):
        out.write(f"  unknown 0x{frame_type:04X} {count:6d}\n")
    out.write(
        f"Errors: header checksum {stats.header_checksum_errors}, payload checksum "
        f"{stats.payload_checksum_errors}, length {stats.length_errors}; "
        f"discarded bytes {stats.discarded_bytes}\n"
        f"Files:\n  {summary.phases_path}\n  {summary.vitals_path}\n"
    )
