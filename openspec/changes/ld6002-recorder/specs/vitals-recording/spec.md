## Purpose

A command-line recorder on the Raspberry Pi that reads the LD6002 radar and saves heart, breathing and distance data as timestamped CSV time series for later analysis.

## ADDED Requirements

### Requirement: Serial connection parameters
The recorder SHALL open a configurable serial device, defaulting to `/dev/serial0`, at a configurable baud rate. The default is automatic detection: the recorder listens briefly at 1 382 400 and 115 200 baud (as the probe does) and records at the rate with valid frames. If no rate yields valid frames, it SHALL exit with an error and the probe's hints instead of recording empty files. It SHALL use 8 data bits, no parity and 1 stop bit. It SHALL NOT send any bytes to the module.

#### Scenario: Default invocation
- **WHEN** the user starts the recorder without port or baud options
- **THEN** it reads from `/dev/serial0`, 8N1, at the detected baud rate

#### Scenario: Explicit baud rate
- **WHEN** the user passes `--baud 115200`
- **THEN** the recorder skips detection and opens the port at 115 200 baud

#### Scenario: Port cannot be opened
- **WHEN** the configured serial device does not exist or permission is denied
- **THEN** the recorder exits with a non-zero status and an error message that names the device. For permission errors the message also suggests adding the user to the `dialout` group.

### Requirement: Session output files
For each session, the recorder SHALL write two CSV files with a header row, UTF-8 encoded, into a configurable output directory. Both file names SHALL share the session start time (e.g. `20261206-213000_phases.csv` and `20261206-213000_vitals.csv`).
- The phases file SHALL have the columns `timestamp,total,breath,heart`.
- The vitals file SHALL have the columns `timestamp,metric,value`, where `metric` is one of `breath_rate`, `heart_rate` or `distance`.

#### Scenario: Phase sample recorded
- **WHEN** a phase sample is decoded during a session
- **THEN** one row with its receive timestamp and the three phase values is appended to the phases file

#### Scenario: Rate recorded
- **WHEN** a heart-rate measurement of 71.0 is decoded
- **THEN** one row `<timestamp>,heart_rate,71.0` is appended to the vitals file

#### Scenario: Distance without valid target
- **WHEN** a distance measurement marked as having no valid target is decoded
- **THEN** no distance row is written

### Requirement: Timestamps
Every row SHALL carry the time the frame was received on the Pi, as Unix epoch seconds with millisecond resolution. Timestamps within one file SHALL never decrease, even if the system clock is adjusted during the session.

#### Scenario: Clock adjustment during session
- **WHEN** NTP steps the system clock backwards during a recording
- **THEN** timestamps in the files keep increasing, because they are derived from a monotonic clock anchored to the wall-clock time at session start

### Requirement: Session duration and termination
The recorder SHALL stop after an optional configurable duration, or when it receives SIGINT (Ctrl+C) or SIGTERM. In every case it SHALL flush and close both files, so that no completed row is lost.

#### Scenario: Timed session
- **WHEN** the user starts the recorder with a duration of 60 seconds
- **THEN** it stops on its own after about 60 seconds, and both files contain complete rows only

#### Scenario: Interrupted session
- **WHEN** the user presses Ctrl+C during a recording
- **THEN** the recorder closes both files cleanly, prints a summary, and exits with status 0

### Requirement: Durability during long sessions
The recorder SHALL flush buffered rows to disk at least once per second, so that a power loss loses at most about the last second of data.

#### Scenario: Power loss
- **WHEN** the Pi loses power during an overnight recording
- **THEN** the files on disk contain all rows received up to about one second before the power loss

### Requirement: Live status and summary
While recording, the recorder SHALL print a status line at least every 5 seconds. The line shows the latest heart rate, the latest breath rate and the latest distance, plus the number of decoding errors so far. At the end it SHALL print a summary with frame counts per type, the error counters from decoding, and the paths of the files written.

#### Scenario: No valid frames received
- **WHEN** no valid frame has been decoded in the first 10 seconds of a session
- **THEN** the recorder prints a warning that points to likely causes: wrong baud rate, wiring, P19 not pulled low, or power

### Requirement: Usage documentation
The project SHALL include a README with:
- a wiring guide for the Raspberry Pi 3B and LD6002, using a dedicated 3.3 V LDO fed from the Pi's 5 V pin;
- the UART configuration steps for the Pi;
- installation and usage of the recorder and probe;
- the protocol reference;
- a troubleshooting section;
- a note that the readings are not suitable for medical use.

#### Scenario: Reproducing the setup from the README
- **WHEN** a person with the listed parts follows the README on a fresh Raspberry Pi OS installation
- **THEN** they can wire the sensor, configure the UART, and produce a recording without consulting any other source
