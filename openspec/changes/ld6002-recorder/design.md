## Context

See proposal.md for the motivation. Constraints that shape the approach:

- **Vendor documentation** (`docs/Respiratory_heart_rate_detection_radar_module_HLK-LD6002_V1.0.pdf`) has the electrical data, the pinout and the boot note, but **no serial protocol**. We reconstructed the protocol from two independent community implementations, which agree with each other:
  - [icewind1991/hlk_ld6002](https://github.com/icewind1991/hlk_ld6002) (Rust, MIT/Apache-2.0, now on Codeberg). The only source that decodes phase frames (`0x0A13`).
  - [phuongnamzz/HLK-LD6002](https://github.com/phuongnamzz/HLK-LD6002) (Arduino, MIT). Checks both checksums; wiring notes ("pull P19 low at power-on"; "some modules come with 115200 baudrate").
- **Target hardware:** Raspberry Pi 3B v1.2, Raspberry Pi OS (Bookworm, Python 3.11; Bullseye, Python 3.9, also possible).
- **Development machine:** Windows. The decoder and its tests must run without the hardware.
- **Data rate is tiny:** about 20 phase frames/s × 21 bytes plus a few rate frames, so under 1 kB/s. Performance is not a concern. Correctness and robustness are.

## Goals / Non-Goals

**Goals:**
- A decoder that is easy to read, has no I/O, and is fully covered by unit tests.
- A recorder that is safe to leave running overnight.
- A README that a student can follow from a bare Pi to a CSV file.
- Source code commented in English that explains *why* (protocol quirks, hardware constraints), not only *what*.

**Non-Goals:**
- Computing our own heart or breath rates from the phases, or any signal processing beyond what the module provides.
- Live plotting, a web UI, a database, MQTT.
- Sending configuration commands to the module, or OTA firmware updates.
- Support for other Pi models, or for USB-UART adapters. These are mentioned in the README only as hints.
- Medical-grade accuracy.

## Decisions

### D1: Wiring and power — dedicated LDO from the 5 V pin
```
  Raspberry Pi 3B header                          HLK-LD6002 (J1)
  pin 2   5V  ---> [LDO 3.3V >=1A] --+-----------> 1  3V3
  pin 6   GND ---------+-------------|--+--------> 2  GND
                       |   100-470uF = = 100nF
                       |             |  |
                       +-------------+--+
                       +---[ 2k ]------------------ 3  P19 (BOOT1, low at power-on)
  pin 10  GPIO15 RXD <----------------------------- 7  TX0
  pin 8   GPIO14 TXD -----(optional, not used)----> 8  RX0
                                                    4,5,6 TX2/AIO1/SCL0: n/c
```
- **Why the LDO and not the Pi's 3V3 pin:** the vendor requires ≥ 1 A, < 50 mV ripple and a switching frequency ≥ 2 MHz if a DC-DC converter is used. The Pi 3B's 3V3 rail comes from an onboard buck converter that is already loaded by the SoC, Wi-Fi and the SD card, and it has little spare current. An LDO adds no switching ripple, and the Pi's 5 V pin is fed almost directly from the USB power supply. The README mentions the 3V3 pin only as an "at your own risk" quick test.
- **P19 through 2 kΩ to GND,** as in the vendor reference schematic. This holds BOOT1 low so that the module boots from flash. (The boot table in the PDF says "Pin8", which conflicts with the pin table. We follow the pin table and the schematic, which the Arduino project confirms.)
- **RX-only data path:** the module streams on its own, so the Pi's TX is not needed. The README shows the TX wire as optional, for future command use.

### D2: UART — PL011 on GPIO14/15 via `dtoverlay=disable-bt`
- The baud rate is 1 382 400. The PL011 with its 48 MHz clock gets within 0.08 % (divisor 2 + 11/64). The Pi 3B's mini-UART can only reach −1.7 % or +2.8 %, which is unreliable.
- On the Pi 3B the PL011 is used by Bluetooth by default. Alternatives considered:
  - `miniuart-bt`: keeps Bluetooth but ties its timing to the core clock;
  - a USB-UART adapter: many cannot do 1.38 Mbaud, and the Rust README warns that CP210x adapters fail silently.
- We chose `disable-bt`, plus `systemctl disable hciuart` on Bullseye and older (Bookworm has no such service; a udev rule attaches Bluetooth, and the overlay already stops it), the serial console turned off via `raspi-config`, and the user added to `dialout`. The device path is `/dev/serial0`.
- Setting the non-standard baud rate: pyserial on Linux sets arbitrary rates through `termios2`/`BOTHER`, so no `stty` tricks are needed. The probe verifies that this works.

### D3: Package layout — pure core, thin I/O shells
```
src/ld6002/
  __init__.py
  protocol.py   checksum(), frame constants, measurement dataclasses,
                FrameDecoder (feed(bytes) -> list[Measurement]; stats)
  serial_io.py  open_port(port, baud) with clear error messages
  recorder.py   session logic: CSV writers, timestamps, flush policy, status
  probe.py      dump / detect / preview
  cli.py        argparse entry points: `ld6002-record`, `ld6002-probe`
tests/
  test_protocol.py, test_recorder.py (with an in-memory fake port)
  fixtures/     real captures from the device (added during bring-up)
pyproject.toml  src layout, console scripts, deps: pyserial; dev: pytest
```
- **Why:** `protocol.py` has no dependencies and can be tested on Windows. The recorder takes any object with a `read()` method, so tests use a fake port that replays fixture bytes. Alternative considered: a single script. It is simpler to start with, but harder to test and to document cleanly.

### D4: Decoder algorithm — incremental buffer with byte-wise resync
- `feed()` appends the incoming chunk to an internal `bytearray`, then loops:
  1. drop bytes until the first `0x01` (counting them as discarded);
  2. wait until 8 header bytes are available;
  3. check the header checksum (on failure: drop 1 byte and go back to step 1);
  4. look up the expected length for the type (on a mismatch for a known type: count a length error, drop 1 byte);
  5. wait for the full frame;
  6. check the payload checksum (on failure: drop 1 byte);
  7. decode with `struct` (`<fff`, `<f`, `<If`).
- Unknown types with a valid header are skipped as a whole frame, with a cap on the declared length (e.g. 1024) so that a corrupt length field cannot stall decoding.
- **Why we check the header checksum early** and drop only 1 byte: the Rust crate skips the header check, and the Arduino library checks it only after buffering the whole frame. Checking early stops a corrupt length field from swallowing valid frames that follow. Dropping 1 byte instead of the whole frame means a real `0x01` inside the junk is found again.
- **Measurements are small frozen dataclasses:** `PhaseSample(total, breath, heart)`, `BreathRate(bpm)`, `HeartRate(bpm)`, `Distance(valid, meters_or_raw)`. The decoder emits them; the recorder stamps them with a time.

### D5: Timestamps — monotonic clock anchored to wall time
At session start we record `t0_wall = time.time()` and `t0_mono = time.monotonic()`. Each row gets `t0_wall + (time.monotonic() - t0_mono)`, rounded to milliseconds. Timestamps are taken when the chunk is read, so frames from the same `read()` share a timestamp. That is acceptable at a 50 ms frame interval with a short read timeout (e.g. 20 ms). Alternative considered: `time.time()` per row, which jumps when NTP syncs. The Pi 3B has no RTC, so NTP often steps the clock right after boot.

### D6: CSV output — standard library `csv`, two files, flush every second
- Columns and file names are as in the `vitals-recording` spec. We keep the values as the module sends them. Units are bpm for the rates; the unit of distance is to be confirmed on the device (see Open Questions).
- `vitals.csv` uses a long format, because the metrics arrive in separate frames.
- We flush at most once a second instead of after every row, to limit SD-card wear while still meeting the "lose at most about 1 s" requirement. No `fsync` (trade-off below).

### D7: Probe — reuses the decoder
Detect mode opens the port at each candidate rate for about 3 s, feeds the bytes to a fresh `FrameDecoder`, and reports bytes received and valid frames. Because it shares the decoder's code, a "valid frame" means exactly what the recorder accepts.

### D8: Documentation style
- Module docstrings explain the protocol and hardware background, with links to the sources.
- Functions carry type hints and docstrings.
- Inline comments sit at the non-obvious spots (the checksum quirk, the P19 boot pin, why a byte is dropped, the timestamp anchoring).
- The README duplicates the protocol table so that it stands on its own.


### D9: Automatic baud rate (added after bring-up)
- Bring-up showed a module with firmware v2.0.7 that sends at 115 200 baud, not the 1 382 400 from the datasheet. At the wrong rate the bytes arrive as nothing but `00`.
- `--baud auto` is now the default for `ld6002-record` and `ld6002-probe dump`. It reuses `probe.detect()` (2 s per rate, without the decoded preview). Startup takes about 4 s longer; `--baud <rate>` skips the step.
- `dump` falls back to 115 200 when nothing is detected, because the bootloader log is readable at that rate.
- The probe also recognises the bootloader log. During bring-up a faulty lab supply made the module reset about every 0.63 s, roughly 140 ms after its main program started. A specific hint pointing to the 3.3 V supply is more useful than "unreadable data".

## Risks / Trade-offs

- [The community protocol may not match this unit's firmware] → Bring-up step 1 is a probe run over SSH. Real captures become test fixtures; we adjust the decoder before writing the recorder.
- [The order of the phase fields (total, breath, heart) is inferred from the PDF wording] → Confirm on real data: the breath component swings slowly at 0.15–0.8 Hz, the heart component faster at 1–2.5 Hz. Correct the column order if needed, and document how we confirmed it.
- [The module may ship at 115 200 baud] → Probe detection; the recorder defaults to `--baud auto` (see D9). Confirmed during bring-up: firmware v2.0.7 sends at 115 200.
- [Power problems corrupt data silently] → LDO wiring, a "symptoms of bad power" section in the README, and a recorder warning when no valid frames arrive.
- [Disabling Bluetooth is a system-wide change on the Pi] → Documented clearly as a deliberate trade-off, with the revert steps.
- [No fsync: a filesystem crash can lose more than 1 s] → Acceptable for experiments. A `--fsync` flag can be added later if needed.
- [Python startup or the GC pausing on the Pi 3B] → Irrelevant at < 1 kB/s; the kernel's UART buffer (4 kB) absorbs pauses of several seconds.

## Migration Plan

Greenfield; there is nothing to migrate. Deployment on the Pi:
1. Wire the hardware as in D1.
2. Configure the UART as in D2 and reboot.
3. Clone the project, create a venv, `pip install .`
4. Run `ld6002-probe detect`.
5. Run `ld6002-record`.

To roll back on the Pi: remove the overlay line and, on older releases, re-enable `hciuart`.

## Open Questions

- The unit of the distance value (metres or centimetres): the Arduino example prints "cm". Confirm with a tape measure during bring-up. This only changes a README note and a column comment.
- How often the module actually sends rate frames: document it from the observed data.
