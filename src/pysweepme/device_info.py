# The MIT License

# Copyright (c) 2026 SweepMe! GmbH (sweep-me.net)

# Permission is hereby granted, free of charge, to any person obtaining a copy of
# this software and associated documentation files (the "Software"), to deal in
# the Software without restriction, including without limitation the rights to
# use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
# of the Software, and to permit persons to whom the Software is furnished to do
# so, subject to the following conditions:

# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.

# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""The keys of the dictionary that a driver's get_device_info() returns.

They say who made the instrument, what it is, which serial number and firmware it has, and when it was calibrated. A
host - a SweepMe! run, Instrument Control or a script - calls `device.get_device_info()` and stores the answer as it
is. EmptyDevice returns {} for drivers that do not override it. A driver fills what its instrument reports:

- A key the instrument does not report is left out, never set to None, "" or a guess; a host that needs every key
  fills the missing ones itself. A `calibration` dict is left out as a whole when the instrument reports none of it.
- Every value is a string with surrounding whitespace removed and otherwise as the instrument reports it: no change of
  case or spelling ("Rigol Technologies" stays as it is), a numeric serial number becomes "123" with leading zeros
  kept. Making spellings of different instruments comparable is left to whoever searches the stored values. The one
  number is the calibration count, an int.
- The driver decides which of the instrument's answers is the serial number (a field of *IDN?, a separate query, the
  USB descriptor, ...), and splits combined answers so that each key holds one value.
- Dates are ISO 8601 (YYYY-MM-DD); the driver converts the instrument's format. A date it cannot read unambiguously
  goes into `extra` as reported instead.
- `calibration` holds only what the instrument itself stores; a date known only from a certificate is not the
  driver's to add.
- Everything else the instrument reports goes into `extra`, e.g. a hardware revision or an FPGA version, as strings
  under snake_case names.

So the dictionary is ready for JSON as it is. The raw answer of get_identification() is not repeated in it: a host
that wants it calls get_identification() itself.

The keys follow the session format of SweepMe!; more keys may follow. Because a TypedDict is a plain dict at run
time, a driver can import DeviceInfo for type checkers only (`if TYPE_CHECKING:`) and still load with a pysweepme
that does not have this module.
"""

from __future__ import annotations

from typing import TypedDict


class CalibrationInfo(TypedDict, total=False):
    """The calibration record the instrument stores, under `calibration` of DeviceInfo; every key is optional."""

    date: str
    """The date of the last calibration, ISO 8601 (YYYY-MM-DD)."""

    due: str
    """The date the next calibration is due, ISO 8601 (YYYY-MM-DD)."""

    count: int
    """The calibration count, which rises with every change of the calibration constants (e.g. SCPI CAL:COUN?)."""

    note: str
    """A text the instrument stores with its calibration, often the certificate number (e.g. SCPI CAL:STR?)."""


class DeviceInfo(TypedDict, total=False):
    """Identity, firmware and calibration of an instrument, as get_device_info() returns them; every key is optional."""

    manufacturer: str
    """The manufacturer as the instrument reports it, e.g. "Rigol Technologies"."""

    model: str
    """The model alone, e.g. "DM3058", without a hardware revision or options."""

    serial_number: str
    """The serial number of the instrument."""

    firmware_version: str
    """The firmware version as the instrument reports it."""

    calibration: CalibrationInfo
    """The instrument's own calibration record: date, due, count and note."""

    extra: dict[str, str]
    """Everything else the instrument reports, as strings under snake_case names, e.g. {"hardware_version": "v1.3"}."""
