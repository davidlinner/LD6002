"""Decoder for the HLK-LD6002 UART protocol (pure Python, no I/O).

The vendor manual for the HLK-LD6002 does not describe the serial protocol at
all. The layout below was reconstructed from two independent community
implementations that agree with each other:

* icewind1991/hlk_ld6002 (Rust, MIT/Apache-2.0)
  https://github.com/icewind1991/hlk_ld6002 (moved to codeberg.org/icewind/hlk_ld6002)
  - the only source that decodes the phase frame (0x0A13)
* phuongnamzz/HLK-LD6002 (Arduino, MIT)
  https://github.com/phuongnamzz/HLK-LD6002
  - checks both checksums

The framing follows the "TinyFrame" library layout::

     offset  0     1..2    3..4     5..6      7        8 .. 8+N-1     8+N
            +-----+-------+--------+---------+--------+--------------+--------+
            | SOF |  ID   |  LEN   |  TYPE   | HEAD   |   PAYLOAD    | DATA   |
            |0x01 | u16BE | u16BE  |  u16BE  | CKSUM  | N bytes, LE  | CKSUM  |
            +-----+-------+--------+---------+--------+--------------+--------+

    * SOF        start-of-frame marker, always 0x01
    * ID         frame counter; we don't need it, so it is ignored
    * LEN        payload length N, big-endian
    * TYPE       payload type, big-endian (see table below)
    * HEAD CKSUM checksum over bytes 0..6
    * PAYLOAD    N bytes; numbers inside are LITTLE-endian (unlike the header)
    * DATA CKSUM checksum over the payload bytes only

    checksum(bytes) = NOT(b0 XOR b1 XOR ... XOR bn), truncated to 8 bits

    TYPE    LEN  payload                                    frame size
    0x0A13  12   float32 total, breath, heart phase         21 bytes
    0x0A14   4   float32 breath rate (breaths per minute)   13 bytes
    0x0A15   4   float32 heart rate (beats per minute)      13 bytes
    0x0A16   8   uint32 flag (1 = target valid), float32    17 bytes
                 distance

The module streams these frames on its own after power-up. No command is
needed. The phase frames arrive about every 50 ms. Breath rate, heart rate and
distance arrive less often, and only after about one minute of settling.

How to use :class:`FrameDecoder`: feed it whatever chunks the serial port
returns. It buffers incomplete frames, validates everything, and returns the
decoded measurements::

    decoder = FrameDecoder()
    for measurement in decoder.feed(port.read(4096)):
        print(measurement)
"""

from __future__ import annotations

import struct
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Union

# --------------------------------------------------------------------------
# Frame constants
# --------------------------------------------------------------------------

#: Start-of-frame marker. Every frame begins with this byte.
SOF = 0x01

#: Bytes before the payload: SOF(1) + ID(2) + LEN(2) + TYPE(2) + HEAD_CKSUM(1)
HEADER_LEN = 8

#: Frame types, as sent big-endian in bytes 5..6 of the header.
TYPE_PHASE = 0x0A13
TYPE_BREATH_RATE = 0x0A14
TYPE_HEART_RATE = 0x0A15
TYPE_DISTANCE = 0x0A16

#: Payload length that each known frame type must declare. A known type with
#: any other length is treated as corrupt, so it can never be misparsed.
EXPECTED_LENGTH: Dict[int, int] = {
    TYPE_PHASE: 12,  # 3 x float32
    TYPE_BREATH_RATE: 4,  # 1 x float32
    TYPE_HEART_RATE: 4,  # 1 x float32
    TYPE_DISTANCE: 8,  # uint32 flag + float32 distance
}

#: Readable names, used in status output and statistics.
TYPE_NAMES: Dict[int, str] = {
    TYPE_PHASE: "phase",
    TYPE_BREATH_RATE: "breath_rate",
    TYPE_HEART_RATE: "heart_rate",
    TYPE_DISTANCE: "distance",
}

#: Frames of unknown type are skipped as a whole, so we have to trust their
#: LEN field. If a corrupt header passed its checksum by chance, a huge LEN
#: would make us wait for (and then throw away) a lot of valid data. Unknown
#: frames longer than this are therefore treated as corrupt instead.
DEFAULT_MAX_UNKNOWN_LEN = 1024


def checksum(data: bytes) -> int:
    """Return the LD6002/TinyFrame checksum of *data*.

    The checksum is the bitwise inverse of the XOR of all bytes. ``& 0xFF``
    keeps the result in 8 bits, because Python's ``~`` works on unbounded
    integers (``~0`` is ``-1``, not ``0xFF``).

    >>> hex(checksum(b""))
    '0xff'
    """
    result = 0
    for byte in data:
        result ^= byte
    return (~result) & 0xFF


def encode_frame(frame_type: int, payload: bytes, frame_id: int = 0) -> bytes:
    """Build a complete, valid frame. This is the exact inverse of the decoder.

    The module itself never needs this (we don't send anything to it). It is
    useful for tests and as executable documentation of the frame layout.
    """
    header = struct.pack(">BHHH", SOF, frame_id, len(payload), frame_type)
    return header + bytes([checksum(header)]) + payload + bytes([checksum(payload)])


# --------------------------------------------------------------------------
# Measurements: what the decoder emits
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class PhaseSample:
    """One sample of the chest-displacement waveforms (frame type 0x0A13).

    The radar measures how far the chest moves via the phase of the 60 GHz
    echo. *total* is the raw displacement signal. *breath* and *heart* are the
    parts the module has filtered out of it: the slow breathing wave and the
    small, faster heartbeat wave. Units are as sent by the module (radians,
    presumably).

    The field order (total, breath, heart) follows the wording of the vendor
    manual. To confirm it on real data, check that *breath* swings slowly
    (about 0.15-0.8 Hz) and *heart* faster (about 1-2.5 Hz).
    """

    total: float
    breath: float
    heart: float


@dataclass(frozen=True)
class BreathRate:
    """Breathing rate computed by the module, breaths per minute (0x0A14)."""

    bpm: float


@dataclass(frozen=True)
class HeartRate:
    """Heart rate computed by the module, beats per minute (0x0A15)."""

    bpm: float


@dataclass(frozen=True)
class Distance:
    """Distance from the radar to the detected target (frame type 0x0A16).

    The module sends a flag. If the flag is not 1, there is no valid target,
    and the number that follows is meaningless. In that case *distance* is
    ``None``. The unit is as sent by the module; the community Arduino example
    labels it "cm".
    """

    distance: Optional[float]

    @property
    def valid(self) -> bool:
        """True if the module reported a valid target."""
        return self.distance is not None


#: Any measurement the decoder can emit.
Measurement = Union[PhaseSample, BreathRate, HeartRate, Distance]


def _decode_payload(frame_type: int, payload: bytes) -> Measurement:
    """Turn a validated payload of a known type into a measurement.

    ``<`` in the struct formats means little-endian, which the payload uses.
    The header uses big-endian instead.
    """
    if frame_type == TYPE_PHASE:
        total, breath, heart = struct.unpack("<fff", payload)
        return PhaseSample(total=total, breath=breath, heart=heart)
    if frame_type == TYPE_BREATH_RATE:
        (bpm,) = struct.unpack("<f", payload)
        return BreathRate(bpm=bpm)
    if frame_type == TYPE_HEART_RATE:
        (bpm,) = struct.unpack("<f", payload)
        return HeartRate(bpm=bpm)
    if frame_type == TYPE_DISTANCE:
        flag, distance = struct.unpack("<If", payload)
        return Distance(distance=distance if flag == 1 else None)
    raise ValueError(f"no decoder for frame type 0x{frame_type:04X}")  # pragma: no cover


# --------------------------------------------------------------------------
# Statistics
# --------------------------------------------------------------------------


@dataclass
class DecoderStats:
    """Counters that show how healthy the byte stream is.

    A good connection shows (almost) only valid frames. Many checksum errors
    point to a baud-rate mismatch, an inaccurate UART clock, electrical noise
    or bad power.
    """

    valid_frames: Counter = field(default_factory=Counter)  # frame type -> count
    unknown_frames: Counter = field(default_factory=Counter)  # frame type -> count
    header_checksum_errors: int = 0
    payload_checksum_errors: int = 0
    length_errors: int = 0
    discarded_bytes: int = 0

    @property
    def total_valid(self) -> int:
        """Number of valid frames of known types."""
        return sum(self.valid_frames.values())

    @property
    def total_errors(self) -> int:
        """Number of frames rejected as corrupt (checksum or length)."""
        return self.header_checksum_errors + self.payload_checksum_errors + self.length_errors


# --------------------------------------------------------------------------
# The decoder
# --------------------------------------------------------------------------


class FrameDecoder:
    """Incremental, self-resynchronising decoder for the LD6002 byte stream.

    The serial port delivers bytes in arbitrary chunks. A frame may be split
    across reads, and after power-up or a glitch the stream may start in the
    middle of a frame. The decoder keeps the unprocessed bytes in a buffer and
    repeats these steps:

    1. Throw away everything before the next SOF byte (0x01).
    2. Wait for the 8 header bytes, then check the header checksum *at once*.
       Doing this before trusting LEN means a corrupt length field cannot make
       us swallow valid frames that follow.
    3. Check that LEN matches the frame type.
    4. Wait for the full frame and check the payload checksum.
    5. Decode the payload.

    When any check fails, only the SOF byte is dropped, not the whole supposed
    frame. A 0x01 byte inside the rejected data may well be the start of the
    next real frame, and this way we find it again.
    """

    def __init__(self, max_unknown_len: int = DEFAULT_MAX_UNKNOWN_LEN) -> None:
        self._buf = bytearray()
        self._max_unknown_len = max_unknown_len
        self.stats = DecoderStats()

    def feed(self, data: bytes) -> List[Measurement]:
        """Add *data* to the buffer. Return all measurements completed by it."""
        self._buf += data
        measurements: List[Measurement] = []
        while True:
            result = self._next_frame()
            if result is None:
                return measurements  # need more bytes
            if result is not _SKIPPED:
                measurements.append(result)

    def _discard(self, count: int) -> None:
        """Drop *count* bytes from the front of the buffer and count them."""
        del self._buf[:count]
        self.stats.discarded_bytes += count

    def _next_frame(self):
        """Process the buffer up to one frame.

        Returns a measurement; ``_SKIPPED`` if bytes were consumed but nothing
        was produced (corrupt or unknown frame); or ``None`` if more bytes are
        needed.
        """
        buf = self._buf

        # Step 1: find the start of a frame.
        start = buf.find(SOF)
        if start < 0:
            self._discard(len(buf))
            return None
        if start > 0:
            self._discard(start)

        # Step 2: header complete? Then validate it before trusting LEN.
        if len(buf) < HEADER_LEN:
            return None
        if checksum(buf[0:7]) != buf[7]:
            self.stats.header_checksum_errors += 1
            self._discard(1)
            return _SKIPPED
        length, frame_type = struct.unpack_from(">HH", buf, 3)

        # Step 3: is LEN plausible for this type?
        expected = EXPECTED_LENGTH.get(frame_type)
        if (expected is not None and length != expected) or (
            expected is None and length > self._max_unknown_len
        ):
            self.stats.length_errors += 1
            self._discard(1)
            return _SKIPPED

        # Step 4: wait for the full frame, then validate the payload.
        frame_len = HEADER_LEN + length + 1
        if len(buf) < frame_len:
            return None
        payload = bytes(buf[HEADER_LEN : HEADER_LEN + length])
        if checksum(payload) != buf[HEADER_LEN + length]:
            self.stats.payload_checksum_errors += 1
            self._discard(1)
            return _SKIPPED

        # The frame is valid. Consume it.
        del buf[:frame_len]
        if expected is None:
            # A valid frame of a type we don't know (maybe newer firmware).
            # Skip it, but count it so that it shows up in diagnostics.
            self.stats.unknown_frames[frame_type] += 1
            return _SKIPPED

        # Step 5: decode.
        self.stats.valid_frames[frame_type] += 1
        return _decode_payload(frame_type, payload)


#: Marker returned by ``_next_frame`` when bytes were consumed without a result.
_SKIPPED = object()
