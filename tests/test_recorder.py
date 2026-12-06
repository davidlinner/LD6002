"""Tests for the recorder and CLI (spec: vitals-recording)."""

import csv
import io
import struct
import threading

import pytest

from fakes import FakeClock, FakePort
from ld6002.cli import (
    AUTO,
    build_probe_parser,
    build_record_parser,
    parse_baud,
    parse_duration,
    record_main,
)
from ld6002.protocol import (
    TYPE_BREATH_RATE,
    TYPE_DISTANCE,
    TYPE_HEART_RATE,
    TYPE_PHASE,
    BreathRate,
    Distance,
    HeartRate,
    PhaseSample,
    encode_frame,
)
from ld6002.recorder import SessionClock, SessionWriter, record

START = 1_765_053_000.0  # some fixed wall-clock time


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def make_stream() -> bytes:
    frames = []
    for i in range(10):
        frames.append(encode_frame(TYPE_PHASE, struct.pack("<fff", 0.5, 0.25, 0.125)))
    frames.append(encode_frame(TYPE_BREATH_RATE, struct.pack("<f", 14.0)))
    frames.append(encode_frame(TYPE_HEART_RATE, struct.pack("<f", 71.0)))
    frames.append(encode_frame(TYPE_DISTANCE, struct.pack("<If", 1, 62.5)))
    frames.append(encode_frame(TYPE_DISTANCE, struct.pack("<If", 0, 99.0)))
    return b"".join(frames)


# -- 4.1 session files -----------------------------------------------------------


def test_session_files_headers_and_rows(tmp_path):
    w = SessionWriter(str(tmp_path), START)
    w.write(START + 0.05, PhaseSample(0.1, 0.2, 0.3))
    w.write(START + 0.5, HeartRate(71.0))
    w.write(START + 0.6, BreathRate(14.5))
    w.write(START + 0.7, Distance(62.5))
    w.write(START + 0.8, Distance(None))  # no valid target -> no row
    w.close()

    assert w.phases_path.endswith("_phases.csv")
    assert w.vitals_path.endswith("_vitals.csv")
    assert w.phases_path[: -len("_phases.csv")] == w.vitals_path[: -len("_vitals.csv")]

    assert read_csv(w.phases_path) == [
        ["timestamp", "total", "breath", "heart"],
        [f"{START + 0.05:.3f}", "0.1", "0.2", "0.3"],
    ]
    assert read_csv(w.vitals_path) == [
        ["timestamp", "metric", "value"],
        [f"{START + 0.5:.3f}", "heart_rate", "71"],
        [f"{START + 0.6:.3f}", "breath_rate", "14.5"],
        [f"{START + 0.7:.3f}", "distance", "62.5"],
    ]


def test_float32_values_are_written_without_noise(tmp_path):
    # 0.1 as float32 is 0.10000000149011612 as a Python float.
    (value,) = struct.unpack("<f", struct.pack("<f", 0.1))
    w = SessionWriter(str(tmp_path), START)
    w.write(START, PhaseSample(value, value, value))
    w.close()
    assert read_csv(w.phases_path)[1][1] == "0.1"


# -- 4.2 timestamps and flushing -------------------------------------------------


def test_timestamps_are_monotonic_even_if_wall_clock_jumps():
    wall, mono = FakeClock(START), FakeClock(50.0)
    clock = SessionClock(wall=wall, mono=mono)
    first = clock.now()
    mono.advance(1.0)
    wall.now -= 3600  # NTP steps the system clock back by an hour
    second = clock.now()
    assert first == START
    assert second == pytest.approx(START + 1.0)


def test_timestamps_have_millisecond_resolution():
    mono = FakeClock(0.0)
    clock = SessionClock(wall=lambda: START, mono=mono)
    mono.advance(0.123456)
    assert clock.now() == round(START + 0.123, 3)


def test_rows_reach_disk_within_flush_interval(tmp_path):
    mono = FakeClock(0.0)
    clock = SessionClock(wall=lambda: START, mono=mono)
    stream = make_stream()
    # One read delivers all data, then the port goes quiet; each read takes 0.1 s.
    port = FakePort(stream, mono, chunk_size=len(stream), seconds_per_read=0.1)

    seen_after_flush = {}

    class Spy(threading.Event):
        """A stop event that peeks at the files while the session is running."""

        def is_set(self):
            if mono() >= 1.25 and not seen_after_flush:
                files = sorted(tmp_path.iterdir())
                seen_after_flush.update({p.name: p.read_text() for p in files})
            return False

    record(port, str(tmp_path), duration=2.0, stop=Spy(), out=io.StringIO(), clock=clock)
    phases = [v for k, v in seen_after_flush.items() if k.endswith("_phases.csv")][0]
    assert phases.count("\n") == 11  # header + 10 rows, already on disk at t=1.25 s


# -- 4.3 session loop --------------------------------------------------------------


def run_session(tmp_path, data, duration=None, stop=None):
    mono = FakeClock(0.0)
    clock = SessionClock(wall=lambda: START, mono=mono)
    port = FakePort(data, mono, chunk_size=21, seconds_per_read=0.02)
    out = io.StringIO()
    summary = record(port, str(tmp_path), duration=duration, stop=stop, out=out, clock=clock)
    return summary, out.getvalue(), port


def test_timed_session_stops_and_writes_complete_rows(tmp_path):
    summary, text, port = run_session(tmp_path, make_stream(), duration=60)
    assert summary.duration == pytest.approx(60, abs=0.05)
    phases = read_csv(summary.phases_path)
    vitals = read_csv(summary.vitals_path)
    assert len(phases) == 11 and all(len(r) == 4 for r in phases)
    assert [r[1] for r in vitals[1:]] == ["breath_rate", "heart_rate", "distance"]
    assert "Session finished" in text and summary.phases_path in text
    assert "phase" in text and "heart_rate" in text  # frame counts in summary
    assert port.written == []  # never sends anything to the module


def test_timestamps_in_files_never_decrease(tmp_path):
    summary, _, _ = run_session(tmp_path, make_stream() * 5, duration=10)
    for path in (summary.phases_path, summary.vitals_path):
        stamps = [float(r[0]) for r in read_csv(path)[1:]]
        assert stamps == sorted(stamps)


def test_stop_event_ends_session_cleanly(tmp_path):
    stop = threading.Event()
    stop.set()  # as if Ctrl+C arrived right away
    summary, text, _ = run_session(tmp_path, make_stream(), stop=stop)
    assert read_csv(summary.phases_path)[0] == ["timestamp", "total", "breath", "heart"]
    assert "Session finished" in text


def test_status_line_every_five_seconds(tmp_path):
    _, text, _ = run_session(tmp_path, make_stream(), duration=16)
    status_lines = [l for l in text.splitlines() if l.startswith("[")]
    assert len(status_lines) == 3  # at 5, 10 and 15 s
    assert "HR 71.0 bpm" in status_lines[-1] and "BR 14.0" in status_lines[-1]


def test_warning_when_no_valid_frames(tmp_path):
    _, text, _ = run_session(tmp_path, bytes(range(256)) * 10, duration=12)
    assert "no valid frame received" in text
    assert "ld6002-probe detect" in text


def test_no_warning_when_frames_arrive(tmp_path):
    _, text, _ = run_session(tmp_path, make_stream(), duration=12)
    assert "no valid frame received" not in text


# -- 4.4 CLI -----------------------------------------------------------------------


def test_parse_duration():
    assert parse_duration("90") == 90
    assert parse_duration("90s") == 90
    assert parse_duration("15m") == 900
    assert parse_duration("8h") == 28800
    with pytest.raises(Exception):
        parse_duration("soon")


def test_record_parser_defaults():
    args = build_record_parser().parse_args([])
    assert args.port == "/dev/serial0"
    assert args.baud == AUTO
    assert args.duration is None


def test_parse_baud():
    assert parse_baud("auto") == AUTO
    assert parse_baud("AUTO") == AUTO
    assert parse_baud("115200") == 115200
    assert build_record_parser().parse_args(["--baud", "1382400"]).baud == 1_382_400
    for bad in ("fast", "0", "-9600"):
        with pytest.raises(Exception):
            parse_baud(bad)


def test_probe_parser_subcommands():
    parser = build_probe_parser()
    assert parser.parse_args(["detect"]).command == "detect"
    args = parser.parse_args(["dump", "--capture", "x.bin", "--seconds", "10"])
    assert (args.command, args.capture, args.seconds) == ("dump", "x.bin", 10.0)


def test_record_main_reports_missing_port(capsys):
    # With the default --baud auto, the error comes from the detection step.
    assert record_main(["--port", "/dev/does-not-exist-ld6002"]) == 2
    assert "/dev/does-not-exist-ld6002" in capsys.readouterr().err


def test_record_main_reports_missing_port_with_explicit_baud(capsys):
    assert record_main(["--port", "/dev/does-not-exist-ld6002", "--baud", "115200"]) == 2
    assert "/dev/does-not-exist-ld6002" in capsys.readouterr().err


def test_record_main_auto_detects_baud(tmp_path, monkeypatch, capsys):
    import ld6002.cli as cli

    opened = []

    def fake_open(port, baud, *args, **kwargs):
        opened.append(baud)
        data = make_stream() if baud == 115_200 else bytes(64)
        return FakePort(data, FakeClock())

    monkeypatch.setattr(cli, "open_port", fake_open)
    monkeypatch.setattr(cli, "AUTO_DETECT_SECONDS", 0.5)
    rc = record_main(["--out", str(tmp_path), "--duration", "1"])
    assert rc == 0
    assert opened == [1_382_400, 115_200, 115_200]  # two probes, then the session
    out = capsys.readouterr().out
    assert "Detected baud rate: 115200" in out


def test_record_main_auto_without_frames_fails(tmp_path, monkeypatch, capsys):
    import ld6002.cli as cli

    monkeypatch.setattr(cli, "open_port", lambda port, baud: FakePort(bytes(64), FakeClock()))
    monkeypatch.setattr(cli, "AUTO_DETECT_SECONDS", 0.5)
    assert record_main(["--out", str(tmp_path)]) == 1
    assert "--baud 115200" in capsys.readouterr().err
