"""Record heart rate and breathing from an HLK-LD6002 60 GHz radar module.

Modules:
    protocol   Pure frame decoder for the module's UART byte stream (no I/O).
    serial_io  Opening the serial port with helpful error messages.
    recorder   Recording session: timestamps, CSV files, status output.
    probe      Bring-up diagnostics: hex dump and baud-rate detection.
    cli        Command-line entry points ``ld6002-record`` / ``ld6002-probe``.
"""

__version__ = "0.1.0"
