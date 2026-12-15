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

"""The dictionary that a driver's get_instrument_info() returns.

It says who made the instrument, what it is, how it identifies itself, which serial number, firmware and hardware
version it has, and what it stores about its calibration. A host - a SweepMe! run, Instrument Control or a script -
calls `device.get_instrument_info()` after connect() and stores the answer as it is.

The dictionary always has every key of InstrumentInfo, and its `calibration` every key of CalibrationInfo; a value
the instrument does not report is None. empty_instrument_info() returns this template with nothing reported, a fresh
copy on every call.

EmptyDevice.get_instrument_info() returns the template with the stripped answer of the driver's own
get_identification() as `identification`, and splits nothing. A driver overrides get_instrument_info() to report
more. An SCPI driver starts from `self.parse_scpi_identification(self.get_identification())`, which also fills
manufacturer, model, serial_number and firmware_version from the four comma-separated fields of IEEE 488.2 (*IDN?);
any other driver starts from `super().get_instrument_info()`. Then it sets the manufacturer as a fixed text, so it is
always spelled the same, and sets or overwrites what else its instrument reports:

- A value the instrument does not report stays None, never "", "0" or a guess.
- Every value is a string with surrounding whitespace removed and otherwise as the instrument reports it: no change of
  case or spelling, a numeric serial number becomes "123" with leading zeros kept. The one number is the calibration
  count, an int.
- Dates are ISO 8601 (YYYY-MM-DD); the driver converts the instrument's format. A date it cannot read unambiguously
  goes into `other` as reported instead. `calibration` holds only what the instrument itself stores.
- Everything else the instrument reports goes into `other`, e.g. an FPGA version or an installed option, as strings
  under snake_case names. It is not standardized: a host decides what it stores of it.

So the dictionary is ready for JSON as it is. Because a TypedDict is a plain dict at run time, a driver can import
InstrumentInfo for type checkers only (`if TYPE_CHECKING:`) and still load with a pysweepme that does not have this
module.
"""

from __future__ import annotations

from typing import TypedDict


class CalibrationInfo(TypedDict):
    """The calibration record the instrument stores, under `calibration` of InstrumentInfo; None where not reported."""

    date: str | None
    """The date of the last calibration, ISO 8601 (YYYY-MM-DD)."""

    due: str | None
    """The date the next calibration is due, ISO 8601 (YYYY-MM-DD)."""

    count: int | None
    """The calibration count, which rises with every change of the calibration constants (e.g. SCPI CAL:COUN?)."""

    note: str | None
    """A text the instrument stores with its calibration, often the certificate number (e.g. SCPI CAL:STR?)."""


class InstrumentInfo(TypedDict):
    """Identity, firmware and calibration of an instrument, as get_instrument_info() returns them; None if unknown."""

    manufacturer: str | None
    """The manufacturer, e.g. "Rigol Technologies"."""

    model: str | None
    """The model as the instrument reports it, e.g. "DM3058"."""

    identification: str | None
    """The answer of the driver's get_identification(), stripped, e.g. the whole answer to *IDN?."""

    serial_number: str | None
    """The serial number of the instrument."""

    firmware_version: str | None
    """The firmware version as the instrument reports it."""

    hardware_version: str | None
    """The hardware version or revision as the instrument reports it, e.g. "v1.3"."""

    calibration: CalibrationInfo
    """The instrument's own calibration record: date, due, count and note."""

    other: dict[str, str]
    """Everything else the instrument reports, as strings under snake_case names, e.g. {"fpga_version": "2.1"}."""


def empty_instrument_info() -> InstrumentInfo:
    """Return the InstrumentInfo of an instrument that reports nothing: every value None, `other` empty.

    Every call returns a new dictionary, so a driver can fill it in place.

    Returns:
        A fresh InstrumentInfo with every key, ready to be filled by get_instrument_info().
    """
    return {
        "manufacturer": None,
        "model": None,
        "identification": None,
        "serial_number": None,
        "firmware_version": None,
        "hardware_version": None,
        "calibration": {"date": None, "due": None, "count": None, "note": None},
        "other": {},
    }
