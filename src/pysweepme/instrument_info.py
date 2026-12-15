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

"""The keys of the dictionary that a driver's get_instrument_info() returns, and the split of an identification.

They say who made the instrument, what it is, how it identifies itself, which serial number and firmware it has, and
what it stores about its calibration. A host - a SweepMe! run, Instrument Control or a script - calls
`device.get_instrument_info()` after connect() and stores the answer as it is.

Most drivers need nothing for it. EmptyDevice.get_instrument_info() calls the driver's own get_identification() and
splits its answer with parse_identification(): the raw answer becomes `identification`, and an answer of the four
comma-separated fields of IEEE 488.2 (*IDN?) also gives manufacturer, model, serial number and firmware version. A
driver without get_identification() gets {}, since the default never asks the instrument itself.

A driver overrides get_instrument_info() only to report what its identification does not hold, e.g. a serial number from
a separate query, the calibration record or a hardware revision; it starts from `super().get_instrument_info()` or calls
parse_identification() itself. Either way:

- The keys are the ones below: those of SweepMe!'s session format, and `extra` for everything else.
- A key the instrument does not report is left out, never set to None, "" or a guess; a host that needs every key
  fills the missing ones itself. `calibration` is left out as a whole when the instrument reports none of it.
- Every value is a string with surrounding whitespace removed and otherwise as the instrument reports it: no change of
  case or spelling ("Rigol Technologies" stays as it is), a numeric serial number becomes "123" with leading zeros
  kept. The one number is the calibration count, an int.
- Dates are ISO 8601 (YYYY-MM-DD); the driver converts the instrument's format. A date it cannot read unambiguously
  goes into `extra` as reported instead. `calibration` holds only what the instrument itself stores.
- Everything else the instrument reports goes into `extra`, e.g. a hardware revision or an FPGA version, as strings
  under snake_case names. A host decides what it stores of `extra`: the session format has no place for it, so
  SweepMe! does not write it for now.

So the dictionary is ready for JSON as it is. Because a TypedDict is a plain dict at run time, a driver can import
InstrumentInfo for type checkers only (`if TYPE_CHECKING:`) and still load with a pysweepme that does not have this
module.
"""

from __future__ import annotations

from typing import Literal, TypedDict


class CalibrationInfo(TypedDict, total=False):
    """The calibration record the instrument stores, under `calibration` of InstrumentInfo; every key is optional."""

    date: str
    """The date of the last calibration, ISO 8601 (YYYY-MM-DD)."""

    due: str
    """The date the next calibration is due, ISO 8601 (YYYY-MM-DD)."""

    count: int
    """The calibration count, which rises with every change of the calibration constants (e.g. SCPI CAL:COUN?)."""

    note: str
    """A text the instrument stores with its calibration, often the certificate number (e.g. SCPI CAL:STR?)."""


class InstrumentInfo(TypedDict, total=False):
    """Identity, firmware and calibration of an instrument, as get_instrument_info() returns them; all keys optional."""

    manufacturer: str
    """The manufacturer as the instrument reports it, e.g. "Rigol Technologies"."""

    model: str
    """The model as the instrument reports it, e.g. "DM3058"."""

    identification: str
    """The answer of the driver's get_identification(), stripped, e.g. the whole answer to *IDN?."""

    serial_number: str
    """The serial number of the instrument."""

    firmware_version: str
    """The firmware version as the instrument reports it."""

    calibration: CalibrationInfo
    """The instrument's own calibration record: date, due, count and note."""

    extra: dict[str, str]
    """Everything else the instrument reports, as strings under snake_case names, e.g. {"hardware_version": "v1.3"}."""


IdentificationField = Literal["manufacturer", "model", "serial_number", "firmware_version"]

IDENTIFICATION_FIELDS: tuple[IdentificationField, ...] = ("manufacturer", "model", "serial_number", "firmware_version")
"""The fields of an IEEE 488.2 identification (*IDN?), in their order."""


def parse_identification(identification: str) -> InstrumentInfo:
    """Return the InstrumentInfo keys that an identification holds.

    The stripped answer becomes `identification`. When it consists of the four comma-separated fields of IEEE 488.2
    (manufacturer, model, serial number, firmware version), each field also becomes its key; a field that is empty or
    "0" means "not reported" and is left out. Any other answer gives `identification` alone, an empty one {}.

    Args:
        identification: The answer of get_identification(), e.g. "Rigol Technologies,DM3058,DM3L000000000,01.01".

    Returns:
        The keys the identification holds, ready to be returned by get_instrument_info() or extended by it.
    """
    identification = identification.strip()
    if not identification:
        return {}
    info: InstrumentInfo = {"identification": identification}
    fields = [field.strip() for field in identification.split(",")]
    if len(fields) == len(IDENTIFICATION_FIELDS):
        for key, value in zip(IDENTIFICATION_FIELDS, fields, strict=True):
            if value and value != "0":
                info[key] = value
    return info
