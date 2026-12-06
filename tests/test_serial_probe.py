"""Tests for serial port opening and the probe (spec: serial-probe)."""

import errno
import io
import struct

import pytest
import serial

from fakes import FakeClock, FakePort
from ld6002.probe import detect, dump
from ld6002.protocol import TYPE_HEART_RATE, TYPE_PHASE, encode_frame
from ld6002.serial_io import DEFAULT_BAUD, PortOpenError, open_port


def sample_stream(n: int = 20) -> bytes:
    return b"".join(
        encode_frame(TYPE_PHASE, struct.pack("<fff", i, i / 2, i / 4))
        + encode_frame(TYPE_HEART_RATE, struct.pack("<f", 70.0 + i))
        for i in range(n)
    )


# -- 3.1 open_port ------------------------------------------------------------


def raising(exc):
    def factory(**kwargs):
        raise exc

    return factory


def test_open_port_passes_8n1_and_baud():
    seen = {}

    def factory(**kwargs):
        seen.update(kwargs)
        return "port"

    assert open_port("/dev/ttyAMA0", DEFAULT_BAUD, serial_factory=factory) == "port"
    assert seen["port"] == "/dev/ttyAMA0"
    assert seen["baudrate"] == 1_382_400
    assert seen["bytesize"] == serial.EIGHTBITS
    assert seen["parity"] == serial.PARITY_NONE
    assert seen["stopbits"] == serial.STOPBITS_ONE


def test_open_port_missing_device():
    exc = serial.SerialException(errno.ENOENT, "could not open port /dev/nope: No such file")
    with pytest.raises(PortOpenError) as info:
        open_port("/dev/nope", serial_factory=raising(exc))
    assert "/dev/nope" in str(info.value)
    assert "does not exist" in str(info.value)


def test_open_port_permission_denied_suggests_dialout():
    exc = serial.SerialException(errno.EACCES, "could not open port: Permission denied")
    with pytest.raises(PortOpenError) as info:
        open_port("/dev/serial0", serial_factory=raising(exc))
    assert "/dev/serial0" in str(info.value)
    assert "dialout" in str(info.value)


# -- 3.2 dump -------------------------------------------------------------------


def test_dump_writes_identical_capture_and_hex():
    data = sample_stream()
    clock = FakeClock()
    out, capture = io.StringIO(), io.BytesIO()
    received = dump(FakePort(data, clock), seconds=5, out=out, capture=capture, clock=clock)
    assert received == data
    assert capture.getvalue() == data
    text = out.getvalue()
    assert data[:16].hex(" ") in text
    assert f"{len(data)} bytes received" in text
    assert "heart_rate" in text  # decoded preview


def test_dump_silent_line():
    clock = FakeClock()
    out = io.StringIO()
    dump(FakePort(b"", clock), seconds=1, out=out, clock=clock)
    assert "0 bytes received" in out.getvalue()
    assert "P19" in out.getvalue()


# -- 3.3 detect -----------------------------------------------------------------


def test_detect_picks_rate_with_valid_frames():
    clock = FakeClock()
    garbage = bytes(range(256)) * 4  # what a wrong baud rate looks like

    def open_at(baud):
        return FakePort(sample_stream() if baud == DEFAULT_BAUD else garbage, clock)

    out = io.StringIO()
    assert detect(open_at, seconds=3, out=out, clock=clock) == DEFAULT_BAUD
    text = out.getvalue()
    assert "Detected baud rate: 1382400" in text
    assert "e.g. HeartRate" in text


def test_detect_unreadable_data():
    clock = FakeClock()
    out = io.StringIO()
    result = detect(lambda baud: FakePort(bytes(range(256)) * 4, clock), out=out, clock=clock)
    assert result is None
    assert "no rate gives frames with valid checksums" in out.getvalue()


def test_detect_closes_ports():
    clock = FakeClock()
    ports = []

    def open_at(baud):
        ports.append(FakePort(b"", clock))
        return ports[-1]

    detect(open_at, out=io.StringIO(), clock=clock)
    assert len(ports) == 2 and all(p.closed for p in ports)
