## Why

We want to record heart rate and breathing without contact, using an HLK-LD6002 60 GHz radar module attached to a Raspberry Pi 3B (v1.2). The vendor manual leaves out the serial protocol entirely and buries critical wiring details: BOOT1/P19 must be held low, the power requirements are strict, and the module uses an unusual 1 382 400 baud UART. Without a reliable guide and a documented decoder, nobody can reproduce the setup.

## What Changes

- New `README.md`:
  - wiring guide for Pi 3B + LD6002, powered from a dedicated 3.3 V LDO fed by the Pi's 5 V rail, with P19 pulled low;
  - Pi UART configuration (PL011 on GPIO14/15, Bluetooth disabled, serial console off);
  - quick start;
  - a protocol reference reconstructed from community projects;
  - troubleshooting, including symptoms of bad power and wrong baud rate.
- New Python package in `src/` (pyserial-based, well-commented):
  - a pure frame decoder for the LD6002 TinyFrame-style protocol (types 0x0A13 phases, 0x0A14 breath rate, 0x0A15 heart rate, 0x0A16 distance) with checksum validation and resynchronisation;
  - a recorder CLI that writes two CSV time series: `phases.csv` (waveforms, ~20 Hz) and `vitals.csv` (breath rate, heart rate, distance);
  - a probe CLI that hex-dumps raw bytes and detects the working baud rate (1 382 400 vs. 115 200).
- Unit tests for the decoder, using synthetic frames and, later, real captures from the device.

## Capabilities

### New Capabilities
- `radar-frame-decoding`: turning the LD6002 UART byte stream into validated, typed measurements (phases, breath rate, heart rate, distance). Includes checksum checks and recovery from corrupt or partial data.
- `vitals-recording`: a command-line recorder that reads the radar on the Pi and saves timestamped measurements to two CSV files for a session of configurable length.
- `serial-probe`: a diagnostic command that shows raw traffic and finds out which baud rate the attached module uses.

### Modified Capabilities
<!-- none: this is a greenfield project -->

## Impact

- New files: `README.md`, `src/ld6002/` (package), `tests/`, `pyproject.toml` or `requirements.txt`.
- New dependency: `pyserial`. Tests use `pytest`.
- Target system: Raspberry Pi 3B v1.2 running Raspberry Pi OS. Requires `/boot/firmware/config.txt` (or `/boot/config.txt`) changes that **disable Bluetooth** on that Pi.
- Hardware: an extra 3.3 V LDO module (≥ 1 A), a 2 kΩ resistor, decoupling/bulk capacitors, and a 5 V / 2.5 A Pi power supply.
- Not medical-grade: the README must say that the readings are for experiments and education only.
