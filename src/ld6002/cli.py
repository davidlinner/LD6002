"""Command-line entry points (installed as console scripts by pyproject.toml).

    ld6002-record [--port /dev/serial0] [--baud 1382400] [--out recordings] [--duration 8h]
    ld6002-probe detect [--port ...] [--seconds 3]
    ld6002-probe dump   [--port ...] [--baud ...] [--seconds 5] [--capture raw.bin]

Both also work as ``python -m ld6002.cli record|probe ...``.
"""

from __future__ import annotations

import argparse
import re
import signal
import sys
import threading
from typing import List, Optional

from . import __version__
from .probe import detect, dump
from .recorder import record
from .serial_io import ALT_BAUD, DEFAULT_BAUD, DEFAULT_PORT, PortOpenError, open_port

_DURATION_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([smh]?)\s*$")
_UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600}


def parse_duration(text: str) -> float:
    """Parse ``90``, ``90s``, ``15m`` or ``8h`` into seconds."""
    match = _DURATION_RE.match(text.lower())
    if not match:
        raise argparse.ArgumentTypeError(f"invalid duration {text!r} (examples: 90, 90s, 15m, 8h)")
    return float(match.group(1)) * _UNIT_SECONDS[match.group(2)]


def _add_port_args(parser: argparse.ArgumentParser, with_baud: bool = True) -> None:
    parser.add_argument(
        "--port", default=DEFAULT_PORT, help=f"serial device (default: {DEFAULT_PORT})"
    )
    if with_baud:
        parser.add_argument(
            "--baud",
            type=int,
            default=DEFAULT_BAUD,
            help=f"baud rate (default: {DEFAULT_BAUD}; some modules use {ALT_BAUD})",
        )


def build_record_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ld6002-record",
        description="Record heart rate, breathing and phase waveforms from an HLK-LD6002 radar "
        "into two CSV files (<start>_phases.csv and <start>_vitals.csv).",
    )
    _add_port_args(parser)
    parser.add_argument(
        "--out", default="recordings", help="output directory (default: ./recordings)"
    )
    parser.add_argument(
        "--duration",
        type=parse_duration,
        default=None,
        help="stop after this time, e.g. 300, 15m, 8h (default: run until Ctrl+C)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def build_probe_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ld6002-probe",
        description="Diagnose the radar connection: show raw bytes or detect the baud rate.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_detect = sub.add_parser("detect", help=f"try {DEFAULT_BAUD} and {ALT_BAUD} baud")
    _add_port_args(p_detect, with_baud=False)
    p_detect.add_argument(
        "--seconds", type=float, default=3.0, help="listening time per rate (default: 3)"
    )

    p_dump = sub.add_parser("dump", help="hex-dump the raw bytes")
    _add_port_args(p_dump)
    p_dump.add_argument("--seconds", type=float, default=5.0, help="duration (default: 5)")
    p_dump.add_argument("--capture", metavar="FILE", help="also save the raw bytes to FILE")
    return parser


def _install_stop_handlers(stop: threading.Event) -> None:
    """Let Ctrl+C (SIGINT) and SIGTERM end the session cleanly instead of
    aborting it. The recorder checks *stop* after every read (about 20 ms)."""

    def handler(signum, frame):
        stop.set()

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


def record_main(argv: Optional[List[str]] = None) -> int:
    args = build_record_parser().parse_args(argv)
    try:
        port = open_port(args.port, args.baud)
    except PortOpenError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    stop = threading.Event()
    _install_stop_handlers(stop)
    try:
        record(port, args.out, duration=args.duration, stop=stop)
    finally:
        port.close()
    return 0


def probe_main(argv: Optional[List[str]] = None) -> int:
    args = build_probe_parser().parse_args(argv)
    try:
        if args.command == "detect":
            found = detect(lambda baud: open_port(args.port, baud), seconds=args.seconds)
            return 0 if found else 1
        port = open_port(args.port, args.baud)
        try:
            if args.capture:
                with open(args.capture, "wb") as capture:
                    dump(port, args.seconds, capture=capture)
                print(f"Raw bytes saved to {args.capture}")
            else:
                dump(port, args.seconds)
        finally:
            port.close()
        return 0
    except PortOpenError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


def main(argv: Optional[List[str]] = None) -> int:
    """``python -m ld6002.cli record ...`` / ``python -m ld6002.cli probe ...``"""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "record":
        return record_main(argv[1:])
    if argv and argv[0] == "probe":
        return probe_main(argv[1:])
    print("usage: python -m ld6002.cli {record|probe} [options]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
