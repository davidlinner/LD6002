# LD6002 radar recorder

Contact-free recording of **heart rate** and **breathing** with an
**HLK-LD6002** 60 GHz radar module attached to a **Raspberry Pi 3B**.

The Pi reads the module's serial output and saves two CSV time series per session:

* `…_vitals.csv`: breath rate, heart rate and distance, as computed by the module
* `…_phases.csv`: the raw chest-movement waveforms (about 20 samples per second)

> **Not a medical device.** The readings are for experiments and education
> only. Do not use them to diagnose, monitor or treat anyone.

---

## Contents

1. [How it works](#1-how-it-works)
2. [Parts list](#2-parts-list)
3. [Wiring](#3-wiring)
4. [Placing the sensor](#4-placing-the-sensor)
5. [Raspberry Pi setup](#5-raspberry-pi-setup)
6. [Installation](#6-installation)
7. [Usage](#7-usage)
8. [Output files](#8-output-files)
9. [Protocol reference](#9-protocol-reference)
10. [Troubleshooting](#10-troubleshooting)
11. [Development](#11-development)
12. [Sources and credits](#12-sources-and-credits)

---

## 1. How it works

The LD6002 is an FMCW radar: it sends 60 GHz chirps (5 mm wavelength) and
measures the echo from your chest. The coarse echo tells it *how far away*
the chest is. That's the "distance" value. The **phase** of the echo shows
tiny changes of that distance with sub-millimetre resolution:

```
  phase change = 4 * pi * displacement / wavelength

  breathing   ~1 - 5   mm chest movement, slow  (0.15 - 0.8 Hz,  9 - 48 /min)
  heartbeat   ~0.1-0.5 mm chest movement, fast  (1    - 2.5 Hz, 60 - 150 /min)
              0.1 mm  ->  ~14 degrees phase change: measurable
```

Breathing and heartbeat overlap in time, but not in frequency. The module
separates them with filters and counts the cycles over a window of several
seconds:

```
  total phase   ~~~~/\/\/\~~~~\/\/\/\~~~~/\/\/\~~~~    big slow wave + small ripples
                          |
         +----------------+-----------------+
         | low-pass  < 0.8 Hz               | band-pass 0.8 - 2.5 Hz
         v                                  v
  breath phase  ___/^^^\___/^^^\___    heart phase  /\/\/\/\/\/\/\/\/\
         |                                  |
         v                                  v
  breath rate (e.g. 15 /min)           heart rate (e.g. 72 bpm)
```

* **Phases** are the waveforms: total, breath and heart, about every 50 ms.
* **Rates** are the finished numbers the module computes from them.

Both are recorded. The phases let you check later *why* a rate looks
strange, or compute rates yourself.

What follows from this:
* The module needs about **1 minute of settling** before the first rates appear.
* The person has to keep **still**. Moving shifts the chest by centimetres and drowns out the 0.1 mm heartbeat. The module then pauses its output.
* Only **one person** may be in front of the sensor.

---

## 2. Parts list

| Part | Notes |
|---|---|
| Raspberry Pi 3B (v1.2), Raspberry Pi OS | Pi 4B and Pi Zero / Zero W / Zero 2 W work too; see [§5 Other models](#other-raspberry-pi-models) |
| **5 V / 2.5 A power supply** for the Pi | The official one. The radar is powered from the Pi's 5 V rail as well |
| HLK-LD6002 radar module | 3.3 V logic, 8-pin header with 2.0 mm pitch |
| **3.3 V LDO regulator module, ≥ 1 A** | e.g. an AMS1117-3.3 board, or a lower-dropout LM1117/MCP1826 board |
| 2 kΩ resistor | Pulls the module's boot pin P19 low (1–10 kΩ also works) |
| 100–470 µF electrolytic capacitor (≥ 6.3 V) + 100 nF ceramic capacitor | Placed directly at the module's 3V3/GND pins |
| Jumper wires (female for the Pi header), breadboard or perfboard | Keep the wires short (< 20 cm) |
| 2.0 mm pitch female header or jumper wires | The LD6002 pin pitch is 2.0 mm, **not** the common 2.54 mm |

---

## 3. Wiring

### Pinout of the LD6002

Front view (antenna side). The pins are at the bottom edge, from left to right:

```
   +-------------------------------+
   |  [antenna]       [antenna]    |
   |                               |
   |                               |
   |  o   o   o   o   o   o   o   o|
   +--+---+---+---+---+---+---+---++
     1   2   3   4   5   6   7   8
    3V3 GND P19 TX2 AIO1 SCL0 TX0 RX0
```

| Pin | Name | Function | Connect to |
|---|---|---|---|
| 1 | 3V3 | Power input 3.3 V (3.2–3.4 V) | LDO output (3.3 V) |
| 2 | GND | Ground | LDO GND **and** Pi GND |
| 3 | P19 | GPIO19 / **BOOT1** | **2 kΩ to GND** |
| 4 | TX2 | GPIO20 | not connected |
| 5 | AIO1 | Analog IO | not connected |
| 6 | SCL0 | GPIO07 | not connected |
| 7 | TX0 | UART transmit (module → Pi) | Pi **GPIO15 / RXD** (header pin 10) |
| 8 | RX0 | UART receive (Pi → module) | optional: Pi GPIO14 / TXD (header pin 8) |

### Wiring diagram

![Wiring diagram: HLK-LD6002 radar connected to a Raspberry Pi 3B via a 3.3 V LDO](docs/wiring.png)

<sub>Vector version: [`docs/wiring.svg`](docs/wiring.svg). The LD6002 is drawn at 2× scale. Breadboard graphics from the
[Fritzing parts library](https://github.com/fritzing/fritzing-parts), CC BY-SA 3.0; this image is licensed
CC BY-SA 3.0 as well.</sub>

The same as text:

```
  Raspberry Pi 3B header                                   HLK-LD6002
  (pin 1 = 3V3 is at the end of the header away from the USB ports)

                        +-----------------+
  pin 2   5V   ------>  | IN   LDO   OUT  |---+------+-------------->  1  3V3
                        |      3.3V       |   |      |
  pin 6   GND  ---+---> | GND   >=1A      |   |      |
                  |     +-----------------+   |      |
                  |                     470uF =  100nF =
                  |                       (+)  |      |
                  +---------------------------+------+------------->  2  GND
                  |
                  +-----------[ 2 kOhm ]--------------------------->  3  P19 (BOOT1)

  pin 10  GPIO15 / RXD  <-------------------------------------------  7  TX0
  pin 8   GPIO14 / TXD  - - - - - - - (optional, not needed) - - - >  8  RX0

                                              not connected:   4 TX2, 5 AIO1, 6 SCL0
```

Pi header pins used (the Pi 3B pinout, top two rows):

```
            3V3  (1) (2)  5V      <-- LDO IN
     GPIO2 SDA1  (3) (4)  5V
     GPIO3 SCL1  (5) (6)  GND     <-- common GND
          GPIO4  (7) (8)  GPIO14 TXD   (optional, to RX0)
            GND  (9) (10) GPIO15 RXD   <-- from TX0
```

| Pi header pin | Signal | Goes to |
|---|---|---|
| 2 | 5 V | LDO input |
| 6 | GND | LDO GND, LD6002 pin 2, 2 kΩ resistor |
| 10 | GPIO15 / RXD | LD6002 pin 7 (TX0) |
| 8 | GPIO14 / TXD | optional: LD6002 pin 8 (RX0) |

The data line is **TX → RX**: the module *transmits* on TX0, and the Pi
*receives* on RXD. The module streams data on its own, so the Pi never
needs to send anything. The TX wire is only useful for future experiments
with commands. Both sides use 3.3 V logic, so **no level shifter** is needed.

### Why P19 must be pulled low

P19 doubles as the chip's **BOOT1** pin and has an internal pull-up. If it
is high (or floating) when the module powers up, the chip starts its serial
**bootloader** instead of the radar firmware, and stays silent. The vendor
reference circuit ties P19 to GND through 2 kΩ. (The boot table in the vendor
PDF says "Pin8"; that is the chip's pin number, not the header pin. Trust the
pin table and the schematic.)

### Why a separate LDO instead of the Pi's 3.3 V pin

The radar is power-hungry and sensitive. The vendor requires:

| Requirement | Pi 3B 3V3 pin | LDO from the 5 V pin |
|---|---|---|
| ≥ 1 A available (peaks up to 600 mA) | shares about 1 A with the SoC, Wi-Fi and SD card | ✔ 1 A of its own |
| ripple < 50 mV | shared with bursty loads (Wi-Fi, SD writes) | ✔ linear regulator: no switching ripple |
| DC-DC switching frequency ≥ 2 MHz | onboard converter switches at about 1.5 MHz | ✔ not a switching regulator |

Bad power does **not** necessarily stop the module from working. It makes the
data noisy: the heartbeat is a 0.1 mm signal, and supply noise ends up in the
phase measurement. There may be no visible error at all. The Pi's 5 V pin
comes almost straight from the USB power supply, so a 2.5 A supply leaves
plenty of headroom.

The LDO dissipates (5 V − 3.3 V) × current, i.e. up to about 1 W at peaks. AMS1117
boards cope with this, but they get warm. Do not cover them.

> **Quick test without an LDO (at your own risk):** you *can* power the module
> from Pi header pin 1 (3V3), with the 470 µF + 100 nF capacitors directly at
> the module. It often works for a first test. If you see under-voltage
> warnings, resets, or unstable readings, switch to the LDO.

### Power alternatives

Two other ways to power the radar. The data wiring (TX0 → RXD, P19 pull-down,
common GND) stays the same in all variants; only the 3.3 V source changes.

| Variant | Power quality | Needs capacitors | Good for |
|---|---|---|---|
| LDO from the Pi's 5 V (above) | very good: no switching ripple | yes (470 µF + 100 nF) | permanent setup |
| **A: lab power supply** at 3.3 V | very good: lab supplies are low-noise | no | development on the desk |
| **B: LM2596 step-down** from the Pi's 5 V | **outside the vendor spec**: switches at ~150 kHz, vendor asks ≥ 2 MHz | no (the board has its own) | when nothing else is available |

#### Variant A: lab power supply

![Wiring variant A: the radar powered by a lab supply set to 3.3 V](docs/wiring-lab-supply.png)

1. **With the output switched off**, set the voltage to **3.30 V** and the
   current limit to about **1 A**. Never set more than 3.5 V; that is the
   module's absolute maximum.
2. Connect the supply's **+** to radar pin 1 (3V3) and its **−** to radar pin 2 (GND).
3. Connect the supply's **−** to Pi GND (header pin 6) as well. Without a
   common ground, the UART signal has no reference and nothing gets through.
4. Power the Pi as usual via its micro-USB socket. Switch the radar on
   *after* the Pi, and off *before* it. Otherwise the radar's TX0 drives the
   RXD pin of an unpowered Pi.
5. Keep the supply wires short and twisted together. A lab supply needs no
   extra capacitors; 100 nF + 10 µF at the radar's pins don't hurt if you
   get some later.

#### Variant B: LM2596 step-down module

![Wiring variant B: the radar powered by an LM2596 step-down module from the Pi's 5 V](docs/wiring-lm2596.png)

1. **Adjust the output before connecting the radar.** Connect only IN+/IN−,
   measure OUT+/OUT− with a multimeter, and turn the trimmer until it reads
   **3.30 V**. New boards often put out much more, which destroys the radar
   instantly (max 3.5 V). Many trimmers need a dozen turns before the voltage changes.
2. Pi header pin 2 (5 V) → **IN+**, Pi GND → **IN−**. **OUT+** → radar pin 1 (3V3),
   **OUT−** → radar pin 2 (GND). Check the labels on your own board: the pad
   order differs between manufacturers.
3. The board's own electrolytic capacitors replace the 470 µF.

Caveats:
* **The switching frequency is outside the vendor spec.** The LM2596 switches
  at about 150 kHz, and its output ripple is typically tens of millivolts. The
  vendor asks for less than 50 mV ripple and at least 2 MHz. Expect noisier phase
  data and possibly fewer heart-rate readings. If you can, record a session with
  variant A and one with B under the same conditions, and compare the error
  counts in the summary and the stability of the values.
* **5 V is near the LM2596's minimum input.** It needs roughly 1.5 V more at
  its input than it outputs. With the radar's load (well below 1 A), 5 V → 3.3 V
  normally works. If the output sags below 3.2 V, feed IN+/IN− from a 7–12 V
  adapter instead. Keep IN− connected to Pi GND.

---

## 4. Placing the sensor

The vendor specifies a range of **0.4–1.5 m** to the chest and a ±60° beam.

```
  sitting / standing                     lying (in bed)

   radar  ---- 0.4 - 1.5 m ---->  O         radar
   [==]  at chest height         /|\        [==]  ~1 m above the head end
                                 / \          \   tilted 45 deg down,
                                               \  pointing at the chest
                                                v
                                       ===========[bed]===========
```

* Point the antenna side at the chest. The pins are on the bottom edge.
* Only **one person** in the beam. Moving fans, curtains and pets also disturb it.
* The person stays **still**. Expect about **1 minute** before the first rates appear.
* A plastic housing is fine (thin, even thickness; ABS/PC/PE). Avoid metal and metallic paint in front of the antenna.

---

## 5. Raspberry Pi setup

### Why the UART needs configuration

According to the datasheet, the module talks at **1 382 400 baud**, an
unusual and very fast rate. (Modules with newer firmware, such as v2.0.7
used while writing this guide, send at 115 200 baud instead. The recorder
detects the rate by itself, see [§7](#7-usage). Set up the PL011 anyway: it
handles both rates, and you can't tell which one your module uses before
it is connected.) The Pi 3B has two UARTs:

| UART | Device | Clock | Achievable rate for 1 382 400 | Usable? |
|---|---|---|---|---|
| PL011 | `/dev/ttyAMA0` | 48 MHz, fractional divider | 1 381 294 (−0.08 %) | ✔ yes |
| mini-UART | `/dev/ttyS0` | core clock, integer divider | 1 358 696 (−1.7 %) or 1 420 454 (+2.8 %) | ✘ unreliable |

By default the Pi 3B uses the good PL011 for **Bluetooth**, and puts the
mini-UART on the GPIO header. We swap this by disabling Bluetooth.

### Steps

1. **Disable the serial console and enable the UART hardware**

   ```bash
   sudo raspi-config
   ```
   *Interface Options → Serial Port*:
   - "Would you like a login shell to be accessible over serial?" → **No**
   - "Would you like the serial port hardware to be enabled?" → **Yes**

   Don't reboot yet.

2. **Give the PL011 to the GPIO pins (disables Bluetooth)**

   Edit the boot configuration. It is `/boot/firmware/config.txt` on
   Raspberry Pi OS Bookworm and later, `/boot/config.txt` on older releases:

   ```bash
   sudo nano /boot/firmware/config.txt
   ```
   Add at the end, in the `[all]` section:
   ```ini
   enable_uart=1
   dtoverlay=disable-bt
   ```

3. **Older releases only: stop the Bluetooth modem service**

   On Raspberry Pi OS Bullseye and older, a service called `hciuart`
   attaches the Bluetooth chip to the UART. Disable it there:

   ```bash
   sudo systemctl disable hciuart
   ```

   On Bookworm and later this service no longer exists. Bluetooth is
   attached by a udev rule instead, and `dtoverlay=disable-bt` already
   stops that. If you see `Failed to disable unit: Unit hciuart.service
   does not exist`, your system is newer. Ignore the message and continue.

4. **Make sure your user may access serial ports**

   ```bash
   groups            # should list "dialout"
   sudo usermod -aG dialout $USER    # only if it doesn't; then log out and in
   ```

5. **Reboot and check**

   ```bash
   sudo reboot
   # after the reboot:
   ls -l /dev/serial0
   # expected:  /dev/serial0 -> ttyAMA0
   ```

   If it points to `ttyS0`, the overlay was not applied. Check the file
   path and spelling from step 2.

**To undo:** remove the `dtoverlay=disable-bt` line, run
`sudo systemctl enable hciuart` (older releases only), and reboot.

### Other Raspberry Pi models

The wiring is the same on every model with the 40-pin header. Pin 2 is
5 V, pin 6 is GND, pin 8 is TXD and pin 10 is RXD. Only the UART setup
differs. Whatever the model, the goal is the same: after the reboot,
`/dev/serial0` must point to `ttyAMA0`, the PL011. The recorder uses the
same port and baud rate everywhere.

| Model | Bluetooth? | Default on GPIO 14/15 | What to do |
|---|---|---|---|
| Pi 3B / 3B+ | yes | mini-UART (`ttyS0`) | Steps above |
| Pi 4B | yes | mini-UART (`ttyS0`) | Steps above, or keep Bluetooth (see below) |
| Pi Zero 2 W | yes | mini-UART (`ttyS0`) | Steps above |
| Pi Zero W / WH | yes | mini-UART (`ttyS0`) | Steps above |
| Pi Zero (no wireless) | no | PL011 (`ttyAMA0`) | Steps 1, 4, 5 only, no overlay needed |

#### Raspberry Pi 4B

The Pi 4 has the same 48 MHz PL011 clock as the Pi 3B, so the default
UART reaches 1 382 400 baud just as well. The steps above work
unchanged. Don't use the mini-UART: its rate follows the core clock,
which the firmware changes at run time.

If you want to **keep Bluetooth**, use one of the Pi 4's four extra
PL011 UARTs instead of disabling Bluetooth. For example, UART3:

1. Do step 1 (console off, hardware on) and step 4 (`dialout`) as above.
2. In `config.txt`, add `dtoverlay=uart3` instead of `dtoverlay=disable-bt`.
3. Move the radar's **TX0 wire to pin 29 (GPIO5, RXD3)**. Optionally,
   radar RX0 goes to pin 7 (GPIO4, TXD3). Power and GND stay the same.
4. Reboot and find the new device:
   ```bash
   ls -l /dev/ttyAMA*
   dmesg | grep -i ttyAMA     # shows which address/UART each device is
   ```
   The new UART usually shows up as `/dev/ttyAMA1` (the exact number can
   depend on the kernel and on how many extra UARTs you enable).
5. Pass it to every command, for example:
   ```bash
   ld6002-probe detect --port /dev/ttyAMA1
   ld6002-record --port /dev/ttyAMA1
   ```

The extra UARTs and their pins (TXD / RXD):

| Overlay | TXD | RXD | Note |
|---|---|---|---|
| `uart2` | GPIO0 (pin 27) | GPIO1 (pin 28) | Pins reserved for HAT EEPROMs; avoid |
| `uart3` | GPIO4 (pin 7) | GPIO5 (pin 29) | Recommended |
| `uart4` | GPIO8 (pin 24) | GPIO9 (pin 21) | Conflicts with SPI0 |
| `uart5` | GPIO12 (pin 32) | GPIO13 (pin 33) | Conflicts with PWM0/1 |

`/dev/serial0` keeps pointing to the Bluetooth side in this setup, so
the default `--port` does not apply.

#### Raspberry Pi Zero, Zero W and Zero 2 W

* **Zero W, Zero WH and Zero 2 W** have Bluetooth wired to the PL011
  exactly like the Pi 3B. Follow the steps above unchanged. There are no
  extra UARTs, so `disable-bt` is the only option.
* **The original Zero (no wireless)** has no Bluetooth. The PL011 is
  already on GPIO 14/15, so skip step 2 (overlay) and step 3. Do step 1
  in raspi-config, step 4, then check `ls -l /dev/serial0` → `ttyAMA0`.
* The Zeros have less CPU, but the recorder needs very little. A
  Zero W (single core) keeps up with ~20 frames per second easily.
* Mind the power budget. Variant B (LM2596) and the LDO draw from the
  5 V pin, which on a Zero is fed straight from the micro-USB **PWR**
  socket. Use a supply rated at 2 A or more.

---

## 6. Installation

On the Pi:

```bash
sudo apt update
sudo apt install -y git python3-venv

# Get the project (or copy it over with scp/rsync):
git clone <repository-url> radar
cd radar

# Raspberry Pi OS Bookworm does not allow pip outside a virtual environment:
python3 -m venv .venv
source .venv/bin/activate
pip install .
```

This installs two commands into the virtual environment: `ld6002-probe` and
`ld6002-record`. Run `source .venv/bin/activate` again in every new shell, or
call them as `.venv/bin/ld6002-record`.

Requirements: Python ≥ 3.9 and `pyserial` (installed automatically).

---

## 7. Usage

### Step 1: check the connection (once, after wiring)

```bash
ld6002-probe detect
```

Real output from a module with firmware v2.0.7 (the numbers will differ):

```
  1382400 baud:   12784 bytes,     0 valid frames,     0 corrupt
   115200 baud:    5159 bytes,   125 valid frames,     0 corrupt

Detected baud rate: 115200
Decoded frames:
  0x0A13 phase            59
  0x0A14 breath_rate      30
  0x0A15 heart_rate        6
  0x0A16 distance         30
  0x0100 (unknown)        36
  ...
  e.g. HeartRate: bpm=98; bpm=98; bpm=98
Errors: header checksum 0, payload checksum 0, length 0; discarded bytes 0
```

The datasheet says 1 382 400 baud, but this module sends at 115 200. At the
wrong rate the bytes arrive as nothing but `00`. That is expected, not a
fault. `(unknown)` frame types are normal too, see [§9](#9-protocol-reference).

If `detect` says it received the module's **bootloader log**, the module is
stuck in a reset loop: see [§10](#10-troubleshooting).

For a raw hex dump, optionally saved to a file:

```bash
ld6002-probe dump --seconds 10 --capture raw.bin
```

`dump` detects the baud rate first, too. If it finds no frames, it dumps at
115 200, the rate at which the bootloader log is readable. Use `--baud` to
choose a rate yourself.

### Step 2: record

```bash
ld6002-record                       # until Ctrl+C, into ./recordings/
ld6002-record --duration 5m         # stop after 5 minutes (also: 300, 300s, 8h)
ld6002-record --out ~/data --baud 115200 --port /dev/ttyAMA0
```

At startup the recorder listens for 2 seconds at each of 1 382 400 and
115 200 baud (`--baud auto`, the default) and records at the rate where valid
frames arrive. With `--baud 115200` (or the rate `detect` found) it skips
this step and starts right away. If no rate gives frames, it stops with the
same hints as `detect`.

```
Detecting baud rate on /dev/serial0 ...
  1382400 baud:    8181 bytes,     0 valid frames,     0 corrupt
   115200 baud:    3285 bytes,    80 valid frames,     0 corrupt

Detected baud rate: 115200

Recording to recordings/20261206-221501_phases.csv
```

While recording, a status line is printed every 5 seconds:

```
[    65 s] HR 71.0 bpm | BR 14.0 /min | dist 62.5 | phases 1298 | errors 0
```

`--` means "no value yet". That's normal for the first minute. **Ctrl+C**
(or `SIGTERM`) ends the session cleanly and prints a summary.

### Overnight recordings

Recording keeps running when the SSH session closes if you start it inside
`tmux`, or with `nohup`:

```bash
sudo apt install -y tmux
tmux new -s radar
ld6002-record --duration 9h
# detach: Ctrl+B, then D    reattach later: tmux attach -t radar
```

Rows are flushed to disk every second, so a power cut loses at most about the
last second.

---

## 8. Output files

Each session writes two files into the output directory. Their names start
with the session's start time:

**`20261206-213000_phases.csv`**: waveforms, about 17–20 rows per second

```csv
timestamp,total,breath,heart
1765053000.051,0.8123,0.441,0.02131
1765053000.101,0.8130,0.4425,0.01980
```

**`20261206-213000_vitals.csv`**: values computed by the module, in long format

```csv
timestamp,metric,value
1765053061.512,breath_rate,14
1765053061.530,heart_rate,71
1765053062.010,distance,62.5
```

| Column | Meaning |
|---|---|
| `timestamp` | Time the data was received on the Pi: Unix epoch seconds, millisecond resolution. Derived from a monotonic clock, so it never jumps backwards, even when NTP corrects the Pi's clock during a session (the Pi has no real-time clock). |
| `total`, `breath`, `heart` | Phase values as sent by the module (unitless, presumably radians). `breath` and `heart` are the filtered components of `total`. |
| `metric` | `breath_rate` (breaths/min), `heart_rate` (beats/min), or `distance` (unit as sent by the module, probably cm; only written when the module reports a valid target) |

The two files are separate because their frames arrive independently and at
different rates. Combine them by timestamp if needed. For example, with pandas:

```python
import pandas as pd

vitals = pd.read_csv("recordings/20261206-213000_vitals.csv")
vitals["time"] = pd.to_datetime(vitals["timestamp"], unit="s")
wide = vitals.pivot_table(index="time", columns="metric", values="value")
hr = wide["heart_rate"].dropna()
```

---

## 9. Protocol reference

The vendor manual does not describe the serial protocol. This section was
reconstructed from community projects ([§12](#12-sources-and-credits)) and is
implemented in [`src/ld6002/protocol.py`](src/ld6002/protocol.py).

**UART:** 1 382 400 baud according to the datasheet; 115 200 baud on
firmware v2.0.7 (the module used for this guide). 8 data bits, no parity,
1 stop bit. The module starts streaming at power-up. No command is needed.

Before the frames start, the module's **bootloader** prints a short plain-text
log at 115 200 baud, e.g. `[Boot Area] APP1 integrity check passed, loading
APP1.`. The decoder skips it. If the log appears again and again, the module
keeps resetting (see [§10](#10-troubleshooting)). `ld6002-probe` recognises it.

**Frame layout** (the "TinyFrame" format):

```
 offset  0     1..2     3..4     5..6      7         8 .. 8+N-1      8+N
        +-----+--------+--------+---------+---------+---------------+---------+
        | SOF |   ID   |  LEN   |  TYPE   | HEAD    |   PAYLOAD     | DATA    |
        | 01  | u16 BE | u16 BE |  u16 BE | CKSUM   | N bytes (LE)  | CKSUM   |
        +-----+--------+--------+---------+---------+---------------+---------+
```

* `ID` is a frame counter and is ignored. `LEN` = N.
* Header fields are **big-endian**. Numbers in the payload are **little-endian**.
* `HEAD CKSUM` covers bytes 0–6. `DATA CKSUM` covers the payload only.
* Checksum = bitwise NOT of the XOR of all covered bytes (8 bits):

  ```python
  def checksum(data):
      x = 0
      for b in data:
          x ^= b
      return (~x) & 0xFF
  ```

**Frame types:**

| TYPE | LEN | Payload | Frame size |
|---|---|---|---|
| `0x0A13` | 12 | `float32` total phase, `float32` breath phase, `float32` heart phase | 21 bytes |
| `0x0A14` | 4 | `float32` breath rate (breaths/min) | 13 bytes |
| `0x0A15` | 4 | `float32` heart rate (beats/min) | 13 bytes |
| `0x0A16` | 8 | `uint32` flag (1 = valid target), `float32` distance | 17 bytes |

**Undocumented frame types.** Firmware v2.0.7 sends more types than the
community projects describe. The decoder checks their checksums, then skips
and counts them. They show up as `unknown` in the probe and in the
session summary. What was seen in a 20 s capture
([`tests/fixtures/ld6002_115200_20s.bin`](tests/fixtures/ld6002_115200_20s.bin)):

| TYPE | LEN | Observed content |
|---|---|---|
| `0x0100` | 23–24 | ASCII debug text, e.g. `heart rate = 112.000000 ` |
| `0x0A04` | 20 | `uint32` 1, two `float32` in 0–1, `int32` −1/0/1, `uint32` 0. Possibly target info (Seeed's MR60BHA2 library, a related module, uses this ID for point-cloud target data) |
| `0x0A17` | 8 | mostly zero, otherwise two `float32` (≈0.4 and ≈0.8) |
| `0x0A18` | 2 | `uint16` 0, 1 or 2 |
| `0x0A38` | 1 | 0, 1 or 2; sent twice per cycle |
| `0x0F09` | 2 | `uint16` 0 or 1. Possibly presence (the MR60BHA2 library uses this ID for human detection) |

**Example:** a heart-rate frame for 72.0 bpm (frame ID 1):

```
01  00 01  00 04  0A 15  E4   00 00 90 42   2D
SOF ID     LEN=4  TYPE   HCK  72.0 (LE)     DCK
```

**How the decoder recovers from errors:** it looks for `0x01` and checks the
header checksum *as soon as* 8 bytes are available, before it trusts `LEN`.
On any failure it drops just one byte and searches again, so a real frame
start inside corrupt data is never missed.

---

## 10. Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| `Serial port /dev/serial0 does not exist` | UART not enabled | Repeat [§5](#5-raspberry-pi-setup), reboot |
| `Permission denied` | User not in `dialout` | `sudo usermod -aG dialout $USER`, log out and back in |
| `Serial port … is busy` | Serial console or Bluetooth still attached | raspi-config: login shell **No**; check `dtoverlay=disable-bt`; on Bullseye or older also `sudo systemctl disable hciuart`; reboot |
| `detect`: 0 bytes at every rate | Wiring, power, or boot pin | Check TX0 → GPIO15 (pin 10), common GND, 3.3 V at the module, **P19 pulled low** |
| `detect`: bytes, but no valid frames | Wrong UART (mini-UART), noise | `ls -l /dev/serial0` must show `ttyAMA0`; shorter wires; common GND |
| `detect`/`dump` report the **bootloader log**, about every 0.6 s; no frames | **Reset loop**: the module resets ~140 ms after its main program starts the radar chip, because the 3.3 V supply sags | Measure the voltage *at the module's pins*; current limit ≥ 1 A; short, thick power wires, no breadboard; check the supply itself (this happened with a faulty lab supply) |
| All bytes are `00` at 1 382 400 baud | Module sends at 115 200 (firmware v2.0.7), or only its bootloader log | Nothing to fix: the default `--baud auto` uses 115 200 automatically |
| `unknown 0x0100`, `0x0A04`, … in the summary | Undocumented frame types of newer firmware | Normal; they are skipped ([§9](#9-protocol-reference)) |
| Many checksum errors in the summary | Electrical noise, bad power, UART clock | Short wires, LDO, capacitors at the module, `ttyAMA0` |
| Phases arrive, but no rates for the first minute | Normal settling time | Wait about 60 s, sit still |
| Rates disappear or jump | Movement, two people, out of range | Stay still, alone, 0.4–1.5 m, facing the antenna |
| Unrealistic values, Pi shows a ⚡ icon or `dmesg` shows under-voltage | Weak power supply | Use a 5 V / 2.5 A supply and the LDO |
| Module gets warm | Normal: up to about 2 W | Allow some airflow; do not enclose it tightly together with the LDO |

Useful checks:

```bash
ls -l /dev/serial0                       # -> ttyAMA0 ?
vcgencmd get_throttled                   # 0x0 = no under-voltage since boot
dmesg | grep -i -E "tty|voltage"
ld6002-probe dump --seconds 3            # are any bytes arriving at all?
ld6002-probe dump --baud 115200 --seconds 3   # bootloader text readable here
```

---

## 11. Development

```
src/ld6002/
  protocol.py   frame decoder: checksum, frame types, resync (no I/O, fully unit-tested)
  serial_io.py  opening the port, with helpful error messages
  recorder.py   session: timestamps, CSV files, flushing, status line, summary
  probe.py      hex dump, baud-rate detection, reset-loop detection, decoded preview
  cli.py        ld6002-record / ld6002-probe entry points, --baud auto
tests/          pytest suite; fakes.py replays bytes without hardware
tests/fixtures/ raw captures from a real module (normal operation, reset loop)
```

The decoder and recorder are tested without any hardware, which also works on Windows or macOS:

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"     # Windows: .venv\Scripts\pip ...
.venv/bin/pytest
```

---

## 12. Sources and credits

* **Vendor manual:** [`docs/Respiratory_heart_rate_detection_radar_module_HLK-LD6002_V1.0.pdf`](docs/Respiratory_heart_rate_detection_radar_module_HLK-LD6002_V1.0.pdf) (Hi-Link, 2023). Electrical data, pinout, boot configuration, placement.
* **[icewind1991/hlk_ld6002](https://github.com/icewind1991/hlk_ld6002)** (Rust, MIT/Apache-2.0; now at [codeberg.org/icewind/hlk_ld6002](https://codeberg.org/icewind/hlk_ld6002)). Frame format and the phase frame `0x0A13`.
* **[phuongnamzz/HLK-LD6002](https://github.com/phuongnamzz/HLK-LD6002)** (Arduino, MIT). Checksums, wiring ("pull P19 low at power-on"), the 115 200 baud variant.
* **[Fritzing parts library](https://github.com/fritzing/fritzing-parts)** (CC BY-SA 3.0). Breadboard graphics of the Raspberry Pi 3B, regulator, LM2596 module, resistor and capacitors in the wiring diagrams in [`docs/`](docs/). The LD6002 and the lab supply are drawn by hand.
* [PlatformIO community thread on the HLK-LD6002](https://community.platformio.org/t/hlk-ld6002-esp32-60ghz-radar-sensor-for-heart-breath-rate-monitoring/47929)
