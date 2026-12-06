"""Opening the radar's serial port, with error messages that help.

Notes on the LD6002 UART:

* The default rate is **1 382 400 baud**, 8N1. Some modules are reported to
  ship at 115 200. ``ld6002-probe detect`` tells you which one you have.
* 1 382 400 is not a "standard" baud rate. pyserial on Linux sets such rates
  through the ``termios2``/``BOTHER`` interface, so no ``stty`` tricks are
  needed. The UART hardware must be able to generate the rate accurately,
  though. On a Raspberry Pi 3B that means the PL011 UART (``/dev/ttyAMA0``,
  enabled on GPIO14/15 with ``dtoverlay=disable-bt``). The mini-UART is off
  by about 1.7 %, which is too much at this speed. See the README.
* We never write to the port. The module streams on its own.
"""

from __future__ import annotations

import errno
from typing import Callable, Optional

import serial

DEFAULT_PORT = "/dev/serial0"
DEFAULT_BAUD = 1_382_400
ALT_BAUD = 115_200

#: Read timeout in seconds. Short, so that timestamps are close to the time
#: the bytes actually arrived (a frame comes every ~50 ms), and so that
#: Ctrl+C and the session timer are handled promptly.
DEFAULT_TIMEOUT = 0.02


class PortOpenError(Exception):
    """The serial port could not be opened. The message says what to do."""


def open_port(
    port: str = DEFAULT_PORT,
    baud: int = DEFAULT_BAUD,
    timeout: float = DEFAULT_TIMEOUT,
    serial_factory: Optional[Callable[..., serial.Serial]] = None,
) -> serial.Serial:
    """Open *port* at *baud*, 8N1, for reading radar data.

    Raises :class:`PortOpenError` with a helpful message if the device does
    not exist, access is denied, or opening fails for another reason.
    *serial_factory* is for tests; by default it is :class:`serial.Serial`.
    """
    factory = serial_factory or serial.Serial
    try:
        return factory(
            port=port,
            baudrate=baud,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=timeout,
        )
    except (serial.SerialException, OSError) as exc:
        raise PortOpenError(_explain(port, baud, exc)) from exc
    except ValueError as exc:
        # pyserial raises ValueError for parameters the driver rejects.
        raise PortOpenError(
            f"Serial port {port}: baud rate {baud} not accepted ({exc})."
        ) from exc


def _explain(port: str, baud: int, exc: Exception) -> str:
    """Build an error message for a failed open, with hints for the usual causes."""
    code = getattr(exc, "errno", None)
    text = str(exc)
    if code == errno.ENOENT or "No such file" in text:
        return (
            f"Serial port {port} does not exist.\n"
            "  - Is the UART enabled? (raspi-config: Interface Options -> Serial Port:\n"
            "    login shell NO, serial hardware YES; plus dtoverlay=disable-bt; reboot)\n"
            "  - Check with: ls -l /dev/serial0 /dev/ttyAMA0"
        )
    if code in (errno.EACCES, errno.EPERM) or "Permission denied" in text:
        return (
            f"Permission denied for serial port {port}.\n"
            "  Add your user to the 'dialout' group and log in again:\n"
            "    sudo usermod -aG dialout $USER"
        )
    if code == errno.EBUSY or "busy" in text.lower():
        return (
            f"Serial port {port} is busy.\n"
            "  Another program uses it (a serial console, another recorder, or the\n"
            f"  Bluetooth, if dtoverlay=disable-bt is missing). Check with: sudo lsof {port}"
        )
    return f"Could not open serial port {port} at {baud} baud: {exc}"
