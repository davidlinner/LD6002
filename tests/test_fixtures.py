"""Tests against raw captures from a real HLK-LD6002 (firmware v2.0.7).

The files in ``tests/fixtures/`` were recorded on a Raspberry Pi 3B with
``ld6002-probe dump --capture``:

* ``ld6002_115200_20s.bin``: 20 s of normal operation at 115 200 baud, with
  a person about 0.5-0.7 m in front of the sensor.
* ``bootloop_115200.bin``: 2 s while the module was stuck in a reset loop
  (the lab supply had a fault). The bootloader prints its log at 115 200.
* ``bootloop_1382400.bin``: the same situation read at 1 382 400 baud. The
  slow 115 200 text arrives as nothing but ``00`` bytes.
"""

import io
import math
from pathlib import Path

import pytest

from fakes import FakeClock, FakePort
from ld6002.probe import boot_log_count, detect, dump
from ld6002.protocol import (
    TYPE_BREATH_RATE,
    TYPE_DISTANCE,
    TYPE_HEART_RATE,
    TYPE_PHASE,
    FrameDecoder,
    PhaseSample,
)
from ld6002.serial_io import ALT_BAUD, DEFAULT_BAUD

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


@pytest.fixture(scope="module")
def normal():
    return load("ld6002_115200_20s.bin")


# -- normal operation ---------------------------------------------------------


def test_real_capture_decodes_without_errors(normal):
    decoder = FrameDecoder()
    decoder.feed(normal)
    stats = decoder.stats
    assert stats.total_errors == 0
    assert stats.discarded_bytes == 0  # every byte belongs to a valid frame


def test_real_capture_contains_all_known_types(normal):
    decoder = FrameDecoder()
    decoder.feed(normal)
    counts = decoder.stats.valid_frames
    # Over 20 s: phases ~10/s, rates and distance ~10/s, heart rate less often.
    assert counts[TYPE_PHASE] > 150
    assert counts[TYPE_BREATH_RATE] > 100
    assert counts[TYPE_DISTANCE] > 100
    assert counts[TYPE_HEART_RATE] > 50


def test_real_capture_unknown_types_are_counted(normal):
    decoder = FrameDecoder()
    decoder.feed(normal)
    # Types this firmware sends that the datasheet does not document.
    assert set(decoder.stats.unknown_frames) == {0x0100, 0x0A04, 0x0A17, 0x0A18, 0x0A38, 0x0F09}


def test_real_capture_values_are_finite(normal):
    for m in FrameDecoder().feed(normal):
        for value in vars(m).values():
            assert value is None or math.isfinite(value)


def test_real_capture_phases_vary(normal):
    phases = [m for m in FrameDecoder().feed(normal) if isinstance(m, PhaseSample)]
    # At the start the module sends all-zero phases while it settles; later
    # the waveforms move.
    assert any(p.total != 0 for p in phases)
    assert len({round(p.breath, 3) for p in phases}) > 20


def test_detect_finds_115200_on_real_data(normal):
    clock = FakeClock()

    def open_at(baud):
        # At the wrong rate the module's output arrives as 00 bytes.
        data = normal if baud == ALT_BAUD else load("bootloop_1382400.bin")
        return FakePort(data, clock, chunk_size=512)

    out = io.StringIO()
    assert detect(open_at, seconds=3, out=out, clock=clock) == ALT_BAUD
    assert "rebooting" not in out.getvalue().lower()
    assert "bootloader" not in out.getvalue()


# -- reset loop ---------------------------------------------------------------


def test_boot_log_count():
    assert boot_log_count(load("bootloop_115200.bin")) >= 2
    assert boot_log_count(load("bootloop_1382400.bin")) == 0
    assert boot_log_count(b"xx[JUMP CODE] Success jump to boot!\r\n") == 1
    assert boot_log_count(b"") == 0


def test_detect_reports_reset_loop():
    clock = FakeClock()
    files = {DEFAULT_BAUD: "bootloop_1382400.bin", ALT_BAUD: "bootloop_115200.bin"}
    out = io.StringIO()
    result = detect(lambda b: FakePort(load(files[b]), clock), seconds=3, out=out, clock=clock)
    assert result is None
    text = out.getvalue()
    assert "bootloader log" in text
    assert "3V3/GND" in text
    assert "no rate gives frames" not in text  # the specific hint replaces the generic one


def test_dump_reports_reset_loop():
    clock = FakeClock()
    out = io.StringIO()
    dump(FakePort(load("bootloop_115200.bin"), clock), seconds=3, out=out, clock=clock)
    assert "bootloader log" in out.getvalue()
