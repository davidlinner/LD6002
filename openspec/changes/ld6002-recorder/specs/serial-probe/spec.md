## Purpose

A diagnostic command for bring-up and troubleshooting. It shows raw radar traffic and finds out which baud rate the attached LD6002 module actually uses, because modules ship with either 1 382 400 or 115 200 baud.

## ADDED Requirements

### Requirement: Raw hex dump
The probe SHALL be able to read from a configurable serial port at a given baud rate for a configurable time, and print the received bytes as a hex dump. Optionally it SHALL also save the raw bytes to a file, so they can be used as test fixtures.

#### Scenario: Dump with capture file
- **WHEN** the user runs the probe in dump mode for 5 seconds with a capture file set
- **THEN** the received bytes are printed as hex, and the identical bytes are saved to the capture file

#### Scenario: Silent line
- **WHEN** no bytes arrive during the dump period
- **THEN** the probe reports that zero bytes were received and lists likely causes: TX0/RX wiring, power, P19 boot pin, UART not enabled

### Requirement: Baud rate detection
The probe SHALL offer a detection mode. It tries at least 1 382 400 and 115 200 baud and, for each rate, reports the number of bytes received and the number of frames that pass both checksums. It SHALL name the rate with valid frames as the detected rate.

#### Scenario: Module at default rate
- **WHEN** the module sends at 1 382 400 baud and the user runs detection
- **THEN** the probe reports valid frames at 1 382 400, none at 115 200, and recommends 1 382 400

#### Scenario: No rate yields valid frames
- **WHEN** bytes are received at some rate, but no rate yields a frame with valid checksums
- **THEN** the probe reports that the data is unreadable and points to likely causes: inaccurate UART clock (e.g. mini-UART in use), electrical noise, or a different protocol

### Requirement: Decoded preview
After detection or a dump, the probe SHALL show a short decoded preview: frame counts per type and the first few decoded values. This confirms the order of the phase fields and the units on real data.

#### Scenario: Preview after successful detection
- **WHEN** detection finds valid frames
- **THEN** the probe prints counts per frame type and example values for each type it saw
