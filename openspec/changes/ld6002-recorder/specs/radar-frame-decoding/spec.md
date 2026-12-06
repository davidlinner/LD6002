## Purpose

Turns the raw byte stream from the HLK-LD6002 radar's UART into validated, typed measurements, so that corrupt, partial or unknown data never reaches a recording.

## ADDED Requirements

### Requirement: Frame structure
The decoder SHALL recognise frames with this layout:
- a start byte `0x01`;
- a 2-byte frame ID, which is ignored;
- a 2-byte big-endian payload length N;
- a 2-byte big-endian frame type;
- a 1-byte header checksum over the first 7 bytes;
- N payload bytes;
- a 1-byte payload checksum over the payload.

Both checksums SHALL be computed as the bitwise inverse of the XOR of the covered bytes, truncated to 8 bits.

#### Scenario: Valid frame is accepted
- **WHEN** the input contains a complete frame whose header and payload checksums are both correct
- **THEN** the decoder emits exactly one measurement for that frame

#### Scenario: Header checksum mismatch
- **WHEN** a frame's header checksum byte does not match the computed value
- **THEN** the decoder emits no measurement for it and counts a header-checksum error

#### Scenario: Payload checksum mismatch
- **WHEN** the header is valid but the payload checksum does not match
- **THEN** the decoder emits no measurement for that frame and counts a payload-checksum error

### Requirement: Supported measurement types
The decoder SHALL decode these frame types. All payload values are little-endian.
- `0x0A13` (12 bytes) gives a phase sample: three 32-bit floats, in the order total phase, breath phase, heart phase.
- `0x0A14` (4 bytes) gives a breath rate in breaths per minute (32-bit float).
- `0x0A15` (4 bytes) gives a heart rate in beats per minute (32-bit float).
- `0x0A16` (8 bytes) gives a distance: a 32-bit unsigned flag followed by a 32-bit float distance. The distance is valid only when the flag equals 1.

#### Scenario: Heart rate frame
- **WHEN** a valid frame of type `0x0A15` with payload float 72.0 arrives
- **THEN** the decoder emits a heart-rate measurement with value 72.0

#### Scenario: Phase frame
- **WHEN** a valid frame of type `0x0A13` with three floats (a, b, c) arrives
- **THEN** the decoder emits one phase sample with total=a, breath=b, heart=c

#### Scenario: Distance without valid target
- **WHEN** a valid frame of type `0x0A16` arrives whose flag is not 1
- **THEN** the decoder emits a distance measurement marked as having no valid target

### Requirement: Length validation and unknown types
The decoder SHALL reject any frame of a known type whose declared length differs from the expected length for that type. It SHALL skip frames of unknown types without failing, and SHALL count them by type ID.

#### Scenario: Wrong length for known type
- **WHEN** a frame of type `0x0A15` declares a payload length of 8
- **THEN** the decoder emits no measurement for it and counts a length error

#### Scenario: Unknown type
- **WHEN** a valid frame of type `0x0F09` arrives
- **THEN** the decoder emits no measurement, counts one unknown frame of type `0x0F09`, and keeps decoding the frames that follow

### Requirement: Resynchronisation
The decoder SHALL recover from junk bytes, truncated frames and checksum failures. It SHALL discard bytes until the next candidate start byte, so that one corrupt frame causes the loss of at most that frame and never stalls decoding.

#### Scenario: Garbage before a frame
- **WHEN** random bytes that contain no valid frame are followed by a valid frame
- **THEN** the decoder emits the measurement of the valid frame

#### Scenario: Start byte inside corrupt data
- **WHEN** a frame with a bad header checksum contains a `0x01` byte that starts a valid frame immediately afterwards
- **THEN** the decoder still finds and emits that valid frame

#### Scenario: Frame split across reads
- **WHEN** a valid frame arrives split across several input chunks of arbitrary size
- **THEN** the decoder emits the same measurement as when it receives the frame in one chunk

### Requirement: Decoding statistics
The decoder SHALL expose counters for:
- valid frames, per type;
- header-checksum errors;
- payload-checksum errors;
- length errors;
- unknown frames;
- discarded bytes.

#### Scenario: Statistics after mixed input
- **WHEN** the decoder has processed two valid heart-rate frames and one frame with a bad payload checksum
- **THEN** the statistics report 2 valid `0x0A15` frames and 1 payload-checksum error
