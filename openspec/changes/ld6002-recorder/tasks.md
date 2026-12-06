## 1. Project setup

- [x] 1.1 Create `pyproject.toml`: src layout, Python >= 3.9, dependency `pyserial`, dev extra `pytest`, console scripts `ld6002-record` and `ld6002-probe`. Verify that `pip install -e .[dev]` succeeds in the local `.venv`.
- [x] 1.2 Create the package skeleton `src/ld6002/` (`__init__.py`, `protocol.py`, `serial_io.py`, `recorder.py`, `probe.py`, `cli.py`) and `tests/`. Verify that `python -c "import ld6002"` works and `pytest` runs (no tests yet).

## 2. Frame decoder (`radar-frame-decoding`)

- [x] 2.1 Implement `checksum()`, the frame constants, the expected-length table and the measurement dataclasses, with a module docstring that documents the protocol and its sources. Verify with unit tests for the checksum, including the empty input (gives 0xFF) and a known frame.
- [x] 2.2 Implement the `FrameDecoder.feed()` happy path for all four types (`0x0A13`, `0x0A14`, `0x0A15`, `0x0A16`, including the distance flag). Verify with tests that build frames from a helper and check the decoded values.
- [x] 2.3 Implement header and payload checksum checks, length validation and skipping of unknown types, with the statistics counters. Verify with one test per error scenario from the spec.
- [x] 2.4 Implement resync: junk prefix, `0x01` inside corrupt data, frames split across chunks (feed byte by byte and in random chunk sizes), and the cap on the length of unknown frames. Verify with the resync scenario tests.

## 3. Serial I/O and probe (`serial-probe`)

- [x] 3.1 Implement `open_port()` (8N1, configurable baud, short read timeout), with clear error messages for a missing device and missing permission (`dialout` hint). Verify with tests that mock `serial.Serial` to raise these errors.
- [x] 3.2 Implement probe `dump` mode (hex dump, optional raw capture file, message for a silent line). Verify with a fake-port test that the capture file is byte-identical to the input.
- [x] 3.3 Implement probe `detect` mode and the decoded preview. Verify with a fake-port test that a valid stream at one rate and garbage at the other gives the correct recommendation.

## 4. Recorder (`vitals-recording`)

- [x] 4.1 Implement the session writers: two CSV files with a shared start-time prefix and headers, with phase rows and vitals rows in long format, and invalid distances skipped. Verify with a test that writes to `tmp_path` and checks headers and rows.
- [x] 4.2 Implement monotonic-anchored timestamps (ms resolution) and flushing at least every second. Verify with a test that uses a fake clock: the timestamps never decrease, and a flush happens after 1 s.
- [x] 4.3 Implement the read loop, the `--duration` option, SIGINT/SIGTERM handling, the status line (every 5 s or less), the "no valid frames after 10 s" warning, and the end-of-session summary. Verify with fake-port tests for a timed stop and for an interrupt that closes the files cleanly.
- [x] 4.4 Wire up the `cli.py` argparse entry points (`--port`, `--baud`, `--out`, `--duration` for record; `dump` and `detect` subcommands for probe). Verify that `ld6002-record --help` and `ld6002-probe --help` show all options.

## 5. README

- [x] 5.1 Write the README sections:
  - overview and medical disclaimer;
  - parts list (LDO ≥ 1 A, 2 kΩ, 100–470 µF + 100 nF, 5 V/2.5 A supply);
  - ASCII wiring diagram and pin table;
  - power rationale and the 3V3-pin caveat;
  - placement (0.4–1.5 m, chest height or 45° above the bed, one person, at rest, about 1 min settle time).

  Verify that every module pin and every Pi pin used appears in the diagram and in the table.
- [x] 5.2 Write the Pi UART setup (raspi-config, `dtoverlay=disable-bt`, `hciuart`, `dialout`, reboot, rollback), installation (venv, `pip install .`) and usage (probe, record, output format with examples). Verify by following it on the Pi in group 6.
- [x] 5.3 Write the protocol reference (frame diagram, checksum, type table, credits to the community projects), a "how it works" section (phases versus rates), and troubleshooting (no bytes, garbage bytes, no valid frames, bad power, no vitals for the first minute). Verify that the README renders correctly as Markdown and that every link resolves.

## 6. Hardware bring-up on the Pi (needs SSH access)

- [x] 6.1 Wire the hardware and apply the UART configuration. Verify that `ls -l /dev/serial0` points to `ttyAMA0` and that Bluetooth is disabled.
- [x] 6.2 Run `ld6002-probe detect` and a 10 s `dump --capture`. Verify that a baud rate with valid frames is reported. Copy the captures into `tests/fixtures/`.
- [ ] 6.3 Add fixture-based tests: decode the real captures with zero checksum errors. Confirm the order of the phase fields (breath slow, heart fast), the distance unit (compare with a tape measure) and the update rates. Update the README and code comments with what was found.
- [ ] 6.4 Record a 5-minute session with one person sitting still at about 0.8 m. Verify that both CSVs are populated, that heart and breath values are plausible (compare with a pulse oximeter or by counting breaths) and that the summary shows few or no errors.
- [ ] 6.5 Do a final pass: follow the README from top to bottom on the Pi and fix any step that differs from reality. Verify that `pytest` passes and `openspec validate ld6002-recorder` succeeds.

## 7. Findings from bring-up

- [x] 7.1 Make `--baud auto` the default for the recorder and `dump` (module with firmware v2.0.7 sends at 115 200). Verify with tests using a fake port and on the Pi.
- [x] 7.2 Recognise the bootloader log in `detect` and `dump` and print a power hint for reset loops. Verify with the captured reset-loop fixtures.
- [x] 7.3 Add the real captures as fixtures (`tests/fixtures/`) and tests: zero errors, all known types present, undocumented types counted.
- [x] 7.4 Document in the README: 115 200 baud, `--baud auto`, undocumented frame types, reset-loop troubleshooting.
