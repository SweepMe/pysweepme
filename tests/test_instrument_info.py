"""Tests of get_instrument_info: the template, the default from get_identification, overrides and the keys."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import textwrap
from typing import TYPE_CHECKING

from pysweepme.commands import command, describe_commands
from pysweepme.EmptyDeviceClass import EmptyDevice
from pysweepme.instrument_info import CalibrationInfo, InstrumentInfo, empty_instrument_info

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


IDN = "Maker Inc,M100,SN0001,1.2.3"


class Plain(EmptyDevice):
    """An older driver without @command and without get_identification."""

    def get_voltage(self) -> float:
        """Measure the voltage."""
        return 1.0


class Identifying(EmptyDevice):
    """A released driver with a plain get_identification and no get_instrument_info of its own."""

    def __init__(self, answer: object = IDN) -> None:
        """Answer with the given identification."""
        super().__init__()
        self.answer = answer
        self.calls = 0

    def get_identification(self) -> object:
        """Return the identification as the instrument would."""
        self.calls += 1
        return self.answer


class Reporting(EmptyDevice):
    """A driver that declares its commands and adds what its identification does not hold."""

    @command(returns=("identification",), reads="state")
    def get_identification(self) -> str:
        """Return the raw identification."""
        return f"{IDN}\n"

    @command(returns=("instrument_info",), reads="state")
    def get_instrument_info(self) -> InstrumentInfo:
        """Add the manufacturer, the calibration record and an FPGA version to the default's answer."""
        info = super().get_instrument_info()
        info["manufacturer"] = "Maker"
        info["calibration"] = {"date": "2026-03-31", "due": "2027-03-31", "count": 7, "note": "CERT-0001"}
        info["extra"] = {"fpga_version": "2.1"}
        return info


def only_identification(identification: str) -> InstrumentInfo:
    """Return the template with nothing but the given identification."""
    info = empty_instrument_info()
    info["identification"] = identification
    return info


def test_the_template_has_every_key_and_nothing_reported() -> None:
    """Every value is None and extra is empty; every call returns new dictionaries, the nested ones included."""
    expected: InstrumentInfo = {
        "manufacturer": None,
        "model": None,
        "identification": None,
        "serial_number": None,
        "firmware_version": None,
        "calibration": {"date": None, "due": None, "count": None, "note": None},
        "extra": {},
    }
    info = empty_instrument_info()
    assert info == expected
    info["calibration"]["count"] = 3
    info["extra"]["fpga_version"] = "2.1"
    assert empty_instrument_info() == expected


def test_without_get_identification_the_default_returns_the_template() -> None:
    """A driver without get_identification reports nothing, but still every key."""
    assert Plain().get_instrument_info() == empty_instrument_info()
    assert not Plain.is_function_overwritten("get_instrument_info")


def test_the_default_returns_the_stripped_identification_and_splits_nothing() -> None:
    """A released driver's get_identification gives identification alone, even when it has the four *IDN? fields."""
    device = Identifying(f"  {IDN}\r\n")
    assert device.get_instrument_info() == only_identification(IDN)
    assert device.calls == 1


def test_the_default_never_breaks_on_an_old_get_identification() -> None:
    """An answer that is no str, or an empty one, leaves identification None."""
    for answer in (None, 42, b"Maker Inc,M100,SN0001,1.2.3", ["Maker Inc"], "", " \n"):
        assert Identifying(answer).get_instrument_info() == empty_instrument_info()


def test_the_default_returns_the_template_when_get_identification_raises(capsys: pytest.CaptureFixture[str]) -> None:
    """A failing get_identification, e.g. before connect(), gives the template and one debug line, not an error."""

    class Failing(EmptyDevice):
        def get_identification(self) -> str:
            msg = "port not open"
            raise ConnectionError(msg)

    assert Failing().get_instrument_info() == empty_instrument_info()
    assert "Failing.get_identification() raised ConnectionError: port not open" in capsys.readouterr().out


def test_the_default_returns_the_template_when_the_debug_line_cannot_be_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A debug line that stdout cannot encode does not keep a failing get_identification from giving the template."""

    class Failing(EmptyDevice):
        def get_identification(self) -> str:
            msg = "\u043f\u043e\u0440\u0442 \u0437\u0430\u043a\u0440\u044b\u0442"  # "port closed" in Cyrillic
            raise ConnectionError(msg)

    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", stdout)

    assert Failing().get_instrument_info() == empty_instrument_info()


def test_the_default_does_not_call_a_get_identification_that_needs_arguments() -> None:
    """get_identification(channel) cannot be called without guessing, so the default does not call it."""
    calls = []

    class Channels(EmptyDevice):
        def get_identification(self, channel: int) -> str:
            calls.append(channel)
            return IDN

    class Optional(EmptyDevice):
        def get_identification(self, channel: int = 1, *args: object, **kwargs: object) -> str:  # noqa: ARG002
            return IDN

    assert Channels().get_instrument_info() == empty_instrument_info()
    assert calls == []
    assert Optional().get_instrument_info() == only_identification(IDN)


def test_the_default_leaves_an_undeclared_driver_undeclared() -> None:
    """The default is not a @command, so a driver without @command still lists its own public methods only."""
    specs = describe_commands(Plain())
    assert [spec.name for spec in specs] == ["get_voltage"]
    assert specs[0].declared is False


def test_a_declared_override_is_a_state_reader() -> None:
    """A driver's own get_instrument_info, declared with @command, is listed as a reader of the instrument's state."""
    specs = {spec.name: spec for spec in describe_commands(Reporting())}
    assert set(specs) == {"get_identification", "get_instrument_info"}
    spec = specs["get_instrument_info"]
    assert (spec.kind, spec.returns, spec.reads, spec.declared) == ("read", ("instrument_info",), "state", True)


def test_an_override_extends_the_default_and_is_ready_for_json() -> None:
    """An override keeps the identification and the None of what it does not set; a JSON round trip is equal."""
    info = Reporting().get_instrument_info()
    assert info["identification"] == IDN
    assert info["manufacturer"] == "Maker"
    assert info["model"] is None
    assert json.loads(json.dumps(info)) == info
    assert isinstance(json.loads(json.dumps(info))["calibration"]["count"], int)
    assert info["extra"] == {"fpga_version": "2.1"}


def test_every_key_is_required() -> None:
    """InstrumentInfo and CalibrationInfo have the documented keys, all of them always present."""
    keys = {"manufacturer", "model", "identification", "serial_number", "firmware_version", "calibration", "extra"}
    assert InstrumentInfo.__required_keys__ == keys
    assert InstrumentInfo.__optional_keys__ == frozenset()
    assert CalibrationInfo.__required_keys__ == {"date", "due", "count", "note"}
    assert CalibrationInfo.__optional_keys__ == frozenset()
    assert set(empty_instrument_info()) == keys


def test_a_driver_that_imports_instrument_info_for_type_checkers_only(tmp_path: Path) -> None:
    """A driver may import InstrumentInfo under TYPE_CHECKING: it loads, and its override is described and called."""
    source = textwrap.dedent(
        '''
        from __future__ import annotations

        from typing import TYPE_CHECKING

        from pysweepme.commands import command
        from pysweepme.EmptyDeviceClass import EmptyDevice

        if TYPE_CHECKING:
            from pysweepme.instrument_info import InstrumentInfo

        class Device(EmptyDevice):
            """A driver written as a separate module."""

            @command(returns=("instrument_info",), reads="state")
            def get_instrument_info(self) -> InstrumentInfo:
                """Report the model."""
                info = super().get_instrument_info()
                info["model"] = "M100"
                return info
        ''',
    )
    path = tmp_path / "type_checking_driver.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("type_checking_driver", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["type_checking_driver"] = module
    try:
        spec.loader.exec_module(module)
        device = module.Device()
        assert device.get_instrument_info() == {**empty_instrument_info(), "model": "M100"}
        described = next(spec for spec in describe_commands(device) if spec.name == "get_instrument_info")
        assert (described.kind, described.reads) == ("read", "state")
    finally:
        del sys.modules["type_checking_driver"]
