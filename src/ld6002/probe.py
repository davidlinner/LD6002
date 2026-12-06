"""Bring-up diagnostics: look at raw radar traffic and find the baud rate.

Run this first after wiring the sensor (spec: serial-probe):

* ``ld6002-probe dump``   prints the received bytes as hex. With
  ``--capture FILE`` it also saves them, e.g. as test fixtures.
* ``ld6002-probe detect`` tries 1 382 400 and 115 200 baud and reports at
  which rate frames with valid checksums arrive. The datasheet says
  1 382 400, but modules with newer firmware use 115 200.

Both modes also recognise the module's **bootloader log**. The bootloader
prints plain text at 115 200 baud every time the module starts. If that
text shows up again and again, the module keeps resetting, almost always
because the 3.3 V supply sags when the radar chip switches on.

Both modes finish with a decoded preview, so you can check on real data
which values arrive and how often.

The functions here receive already-opened port objects (or a function that
opens one), and an injectable clock. That way they can be tested without
hardware.
"""

from __future__ import annotations

import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import IO, Callable, Dict, Iterable, List, Optional

from .protocol import TYPE_NAMES, FrameDecoder, Measurement
from .serial_io import ALT_BAUD, DEFAULT_BAUD

#: How many example values per frame type the preview shows.
PREVIEW_EXAMPLES = 3

#: Bytes per line in the hex dump.
HEX_WIDTH = 16

HINTS_SILENT = """\
No bytes received. Check:
  - wiring: module TX0 (pin 7) -> Pi GPIO15/RXD (header pin 10), common GND
  - power: 3.3 V at the module (3.2-3.4 V), LDO able to deliver >= 1 A
  - boot pin: module P19 (pin 3) must be pulled to GND (2 kOhm) at power-up
  - UART enabled: dtoverlay=disable-bt, serial console off, rebooted"""

HINTS_UNREADABLE = """\
Bytes arrive, but no rate gives frames with valid checksums. Possible causes:
  - inaccurate UART clock: is the mini-UART (ttyS0) in use instead of the
    PL011 (ttyAMA0)? Check: ls -l /dev/serial0
  - electrical noise: long or unshielded wires, missing common ground
  - bad power: ripple on the 3.3 V supply
  - a module with a different firmware/protocol"""

HINTS_REBOOTING = """\
The module's bootloader log was received ("[Boot Area] ... loading APP1"),
{seen}. The module resets right after the radar chip starts, and
never gets to send measurement frames. Check the 3.3 V supply:
  - measure the voltage directly at the module's 3V3/GND pins (3.2-3.4 V)
  - current limit >= 1 A; short, thick power wires; avoid breadboard contacts
  - LDO/step-down module able to deliver >= 1 A without dropping"""

#: Text that only the module's bootloader prints (seen on firmware v2.0.7).
BOOT_LOG_MARKERS = (b"[Boot Area]", b"[JUMP CODE]", b"Location: boot area")


def boot_log_count(data: bytes) -> int:
    """Return how many module start-ups the bootloader text in *data* shows.

    Counts the "boot area" banner. If there is none, but another bootloader
    marker is present (the capture started in the middle of the log), the
    result is 1.
    """
    banners = data.count(b"Location: boot area")
    if banners:
        return banners
    return 1 if any(marker in data for marker in BOOT_LOG_MARKERS) else 0


def rebooting_hint(count: int) -> str:
    """The power hint, phrased for how many start-ups were seen."""
    seen = f"{count} start-ups while listening" if count > 1 else "at least one start-up"
    return HINTS_REBOOTING.format(seen=seen)


def read_for(port, seconds: float, clock: Callable[[], float] = time.monotonic) -> bytes:
    """Read from *port* for *seconds* and return everything received."""
    chunks: List[bytes] = []
    deadline = clock() + seconds
    while clock() < deadline:
        chunk = port.read(4096)
        if chunk:
            chunks.append(chunk)
    return b"".join(chunks)


def hex_dump(data: bytes, out: IO[str]) -> None:
    """Print *data* as offset + hex bytes, ``HEX_WIDTH`` per line."""
    for offset in range(0, len(data), HEX_WIDTH):
        line = data[offset : offset + HEX_WIDTH]
        out.write(f"{offset:08x}  {line.hex(' ')}\n")


def print_preview(decoder: FrameDecoder, measurements: Iterable[Measurement], out: IO[str]) -> None:
    """Print frame counts per type, a few example values, and error counters."""
    examples: Dict[str, List[Measurement]] = defaultdict(list)
    for m in measurements:
        name = type(m).__name__
        if len(examples[name]) < PREVIEW_EXAMPLES:
            examples[name].append(m)

    stats = decoder.stats
    out.write("Decoded frames:\n")
    if not stats.valid_frames and not stats.unknown_frames:
        out.write("  (none)\n")
    for frame_type, count in sorted(stats.valid_frames.items()):
        out.write(f"  0x{frame_type:04X} {TYPE_NAMES[frame_type]:<12} {count:6d}\n")
    for frame_type, count in sorted(stats.unknown_frames.items()):
        out.write(f"  0x{frame_type:04X} {'(unknown)':<12} {count:6d}\n")
    for name, values in examples.items():
        out.write(f"  e.g. {name}: " + "; ".join(_short(v) for v in values) + "\n")
    out.write(
        "Errors: header checksum {0.header_checksum_errors}, payload checksum "
        "{0.payload_checksum_errors}, length {0.length_errors}; discarded bytes "
        "{0.discarded_bytes}\n".format(stats)
    )


def _short(m: Measurement) -> str:
    """Compact, readable form of a measurement for the preview."""
    fields = ", ".join(
        f"{k}={v:.4g}" if isinstance(v, float) else f"{k}={v}" for k, v in vars(m).items()
    )
    return fields


def dump(
    port,
    seconds: float,
    out: IO[str] = sys.stdout,
    capture: Optional[IO[bytes]] = None,
    clock: Callable[[], float] = time.monotonic,
) -> bytes:
    """Hex-dump everything received for *seconds*; optionally save the raw bytes.

    Returns the received bytes.
    """
    data = read_for(port, seconds, clock)
    if capture is not None:
        capture.write(data)
    hex_dump(data, out)
    out.write(f"\n{len(data)} bytes received in {seconds:g} s\n")
    if not data:
        out.write(HINTS_SILENT + "\n")
        return data
    decoder = FrameDecoder()
    print_preview(decoder, decoder.feed(data), out)
    boots = boot_log_count(data)
    if boots:
        out.write("\n" + rebooting_hint(boots) + "\n")
    return data


@dataclass
class RateResult:
    """Outcome of listening at one baud rate."""

    baud: int
    bytes_received: int
    valid_frames: int
    decoder: FrameDecoder
    measurements: List[Measurement]
    boot_logs: int = 0


def detect(
    open_at: Callable[[int], object],
    rates: Iterable[int] = (DEFAULT_BAUD, ALT_BAUD),
    seconds: float = 3.0,
    out: IO[str] = sys.stdout,
    clock: Callable[[], float] = time.monotonic,
    preview: bool = True,
) -> Optional[int]:
    """Listen at each baud rate and return the one with the most valid frames.

    *open_at(baud)* must return an open port object with ``read()`` and
    ``close()``. Returns ``None`` if no rate yields a valid frame.
    With ``preview=False`` (used by the recorder's automatic detection) the
    decoded preview is left out; the per-rate lines and hints stay.
    """
    results: List[RateResult] = []
    for baud in rates:
        port = open_at(baud)
        try:
            # Drop bytes that were buffered before we switched to this rate.
            if hasattr(port, "reset_input_buffer"):
                port.reset_input_buffer()
            data = read_for(port, seconds, clock)
        finally:
            port.close()
        decoder = FrameDecoder()
        measurements = decoder.feed(data)
        results.append(
            RateResult(
                baud,
                len(data),
                decoder.stats.total_valid,
                decoder,
                measurements,
                boot_log_count(data),
            )
        )
        out.write(
            f"{baud:>9} baud: {len(data):7d} bytes, {decoder.stats.total_valid:5d} valid frames, "
            f"{decoder.stats.total_errors:5d} corrupt\n"
        )

    best = max(results, key=lambda r: r.valid_frames)
    boots = max(r.boot_logs for r in results)
    if best.valid_frames == 0:
        if boots:
            out.write("\n" + rebooting_hint(boots) + "\n")
        elif any(r.bytes_received for r in results):
            out.write("\n" + HINTS_UNREADABLE + "\n")
        else:
            out.write("\n" + HINTS_SILENT + "\n")
        return None

    out.write(f"\nDetected baud rate: {best.baud}\n")
    if preview:
        print_preview(best.decoder, best.measurements, out)
    if boots:
        # Frames arrive, but the module also restarted while we listened.
        out.write("\nWarning: " + rebooting_hint(boots) + "\n")
    return best.baud
