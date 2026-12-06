"""Tests for the LD6002 frame decoder (spec: radar-frame-decoding)."""

import random
import struct

import pytest

from ld6002.protocol import (
    TYPE_BREATH_RATE,
    TYPE_DISTANCE,
    TYPE_HEART_RATE,
    TYPE_PHASE,
    BreathRate,
    Distance,
    FrameDecoder,
    HeartRate,
    PhaseSample,
    checksum,
    encode_frame,
)


# -- helpers ---------------------------------------------------------------


def heart_frame(bpm: float, frame_id: int = 0) -> bytes:
    return encode_frame(TYPE_HEART_RATE, struct.pack("<f", bpm), frame_id)


def breath_frame(bpm: float) -> bytes:
    return encode_frame(TYPE_BREATH_RATE, struct.pack("<f", bpm))


def phase_frame(total: float, breath: float, heart: float) -> bytes:
    return encode_frame(TYPE_PHASE, struct.pack("<fff", total, breath, heart))


def distance_frame(flag: int, distance: float) -> bytes:
    return encode_frame(TYPE_DISTANCE, struct.pack("<If", flag, distance))


# -- 2.1 checksum and frame layout -----------------------------------------


def test_checksum_of_empty_input_is_0xff():
    assert checksum(b"") == 0xFF


def test_checksum_is_inverted_xor():
    # 0x01 ^ 0x02 ^ 0x04 = 0x07, inverted -> 0xF8
    assert checksum(bytes([0x01, 0x02, 0x04])) == 0xF8


def test_known_heart_rate_frame_bytes():
    # Built by hand from the protocol description: heart rate 72.0 bpm.
    # float32 72.0 = 0x42900000, little-endian on the wire: 00 00 90 42
    frame = heart_frame(72.0, frame_id=0x0001)
    header = bytes([0x01, 0x00, 0x01, 0x00, 0x04, 0x0A, 0x15])
    payload = bytes([0x00, 0x00, 0x90, 0x42])
    assert frame == header + bytes([checksum(header)]) + payload + bytes([checksum(payload)])
    assert len(frame) == 13
    # The same bytes are shown as the example in README section 9.
    assert frame.hex(" ") == "01 00 01 00 04 0a 15 e4 00 00 90 42 2d"
    assert checksum(payload) == (~(0x90 ^ 0x42)) & 0xFF


# -- 2.2 happy path ---------------------------------------------------------


def test_heart_rate_frame():
    assert FrameDecoder().feed(heart_frame(72.0)) == [HeartRate(bpm=72.0)]


def test_breath_rate_frame():
    assert FrameDecoder().feed(breath_frame(14.5)) == [BreathRate(bpm=14.5)]


def test_phase_frame():
    (sample,) = FrameDecoder().feed(phase_frame(1.5, -0.25, 0.125))
    assert sample == PhaseSample(total=1.5, breath=-0.25, heart=0.125)


def test_phase_frame_float32_precision():
    (sample,) = FrameDecoder().feed(phase_frame(0.1, 0.2, 0.3))
    assert sample.total == pytest.approx(0.1, rel=1e-6)
    assert sample.heart == pytest.approx(0.3, rel=1e-6)


def test_distance_with_valid_target():
    (d,) = FrameDecoder().feed(distance_frame(1, 62.5))
    assert d == Distance(distance=62.5)
    assert d.valid


def test_distance_without_valid_target():
    (d,) = FrameDecoder().feed(distance_frame(0, 123.0))
    assert d.distance is None
    assert not d.valid


def test_several_frames_in_one_chunk_keep_order():
    data = phase_frame(1, 2, 3) + breath_frame(15) + heart_frame(70) + distance_frame(1, 80)
    assert FrameDecoder().feed(data) == [
        PhaseSample(1, 2, 3),
        BreathRate(15),
        HeartRate(70),
        Distance(80),
    ]


# -- 2.3 validation and statistics -----------------------------------------


def test_header_checksum_mismatch():
    frame = bytearray(heart_frame(72.0))
    frame[7] ^= 0xFF
    decoder = FrameDecoder()
    assert decoder.feed(bytes(frame)) == []
    assert decoder.stats.header_checksum_errors == 1
    assert decoder.stats.total_valid == 0


def test_payload_checksum_mismatch():
    frame = bytearray(heart_frame(72.0))
    frame[-1] ^= 0xFF
    decoder = FrameDecoder()
    assert decoder.feed(bytes(frame)) == []
    assert decoder.stats.payload_checksum_errors == 1


def test_wrong_length_for_known_type():
    # A heart-rate frame claiming 8 payload bytes (expected: 4).
    frame = encode_frame(TYPE_HEART_RATE, bytes(8))
    decoder = FrameDecoder()
    assert decoder.feed(frame) == []
    assert decoder.stats.length_errors == 1
    assert decoder.stats.total_valid == 0


def test_unknown_type_is_skipped_and_counted():
    unknown = encode_frame(0x0F09, b"\x01\x00\x00\x00")
    decoder = FrameDecoder()
    assert decoder.feed(unknown + heart_frame(66.0)) == [HeartRate(66.0)]
    assert decoder.stats.unknown_frames[0x0F09] == 1
    assert decoder.stats.total_errors == 0


def test_statistics_after_mixed_input():
    bad = bytearray(heart_frame(80.0))
    bad[-1] ^= 0x55
    decoder = FrameDecoder()
    decoder.feed(heart_frame(70.0) + bytes(bad) + heart_frame(71.0))
    assert decoder.stats.valid_frames[TYPE_HEART_RATE] == 2
    assert decoder.stats.payload_checksum_errors == 1


# -- 2.4 resynchronisation ---------------------------------------------------


def test_garbage_before_frame():
    garbage = bytes([0x55, 0xAA, 0x00, 0xFF, 0x13, 0x0A] * 10)
    decoder = FrameDecoder()
    assert decoder.feed(garbage + heart_frame(72.0)) == [HeartRate(72.0)]
    assert decoder.stats.discarded_bytes == len(garbage)


def test_garbage_containing_sof_bytes():
    garbage = bytes([0x01, 0x22, 0x01, 0x01, 0x99, 0x01, 0x00, 0x00, 0x00, 0x01])
    assert FrameDecoder().feed(garbage + heart_frame(72.0)) == [HeartRate(72.0)]


def test_valid_frame_inside_corrupt_frame_is_found():
    # A frame whose header checksum is broken, immediately followed by a valid
    # frame. Its corrupt header declares a long payload; because the header
    # checksum is checked first, that length is never trusted.
    corrupt = bytearray(encode_frame(TYPE_PHASE, bytes(12)))
    corrupt[7] ^= 0xFF
    data = bytes(corrupt[:8]) + heart_frame(72.0)
    decoder = FrameDecoder()
    assert decoder.feed(data) == [HeartRate(72.0)]
    assert decoder.stats.header_checksum_errors == 1


def test_valid_frame_after_truncated_frame():
    # The stream was cut in the middle of a phase frame (e.g. after a glitch).
    truncated = phase_frame(1, 2, 3)[:14]
    decoder = FrameDecoder()
    assert decoder.feed(truncated + heart_frame(72.0)) == [HeartRate(72.0)]


def test_frame_fed_byte_by_byte():
    decoder = FrameDecoder()
    out = []
    for byte in phase_frame(1.0, 2.0, 3.0):
        out += decoder.feed(bytes([byte]))
    assert out == [PhaseSample(1.0, 2.0, 3.0)]


def test_random_chunking_gives_same_result():
    stream = b"\x00\x13" + b"".join(
        phase_frame(i, -i, i / 2) + heart_frame(60 + i) + distance_frame(i % 2, i)
        for i in range(50)
    )
    expected = FrameDecoder().feed(stream)
    assert len(expected) == 150

    rng = random.Random(1234)
    for _ in range(20):
        decoder = FrameDecoder()
        out, pos = [], 0
        while pos < len(stream):
            step = rng.randint(1, 40)
            out += decoder.feed(stream[pos : pos + step])
            pos += step
        assert out == expected


def test_huge_length_of_unknown_type_is_rejected():
    # A header that passes its checksum but declares 60000 bytes of an unknown
    # type must not make the decoder wait for 60 kB of data.
    header = struct.pack(">BHHH", 0x01, 0, 60000, 0x7777)
    header += bytes([checksum(header)])
    decoder = FrameDecoder(max_unknown_len=1024)
    assert decoder.feed(header + heart_frame(72.0)) == [HeartRate(72.0)]
    assert decoder.stats.length_errors == 1


def test_incomplete_frame_waits_for_more_data():
    frame = heart_frame(72.0)
    decoder = FrameDecoder()
    assert decoder.feed(frame[:10]) == []
    assert decoder.stats.total_errors == 0
    assert decoder.feed(frame[10:]) == [HeartRate(72.0)]
