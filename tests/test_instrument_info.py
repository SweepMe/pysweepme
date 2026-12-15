"""Tests of get_instrument_info: the default from get_identification, parse_identification, overrides and the keys."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import textwrap
from typing import TYPE_CHECKING

from pysweepme.commands import command, describe_commands
from pysweepme.EmptyDeviceClass import EmptyDevice
from pysweepme.instrument_info import CalibrationInfo, InstrumentInfo, parse_identification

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
    """A driver that declares its commands and adds the calibration record to the default's answer."""

    @command(returns=("identification",), reads="state")
    def get_identification(self) -> str:
        """Return the raw identification."""
        return f"{IDN}\n"

    @command(returns=("instrument_info",), reads="state")
    def get_instrument_info(self) -> InstrumentInfo:
        """Add the calibration record and a hardware revision to what the identification holds."""
        info = super().get_instrument_info()
        info["calibration"] = {"date": "2026-03-31", "due": "2027-03-31", "count": 7, "note": "CERT-0001"}
        info["extra"] = {"hardware_version": "B"}
        return info


def test_parse_an_ieee_488_2_identification() -> None:
    """Four comma-separated fields give their keys and the stripped raw answer."""
    assert parse_identification(f"  {IDN}\r\n") == {
        "identification": IDN,
        "manufacturer": "Maker Inc",
        "model": "M100",
        "serial_number": "SN0001",
        "firmware_version": "1.2.3",
    }


def test_parse_leaves_out_fields_that_are_not_reported() -> None:
    """A field of "0" or an empty field is left out; the others keep their spelling and leading zeros."""
    assert parse_identification("Maker Inc, M100 ,0,") == {
        "identification": "Maker Inc, M100 ,0,",
        "manufacturer": "Maker Inc",
        "model": "M100",
    }
    assert parse_identification("maker,m1,0042,v1")["serial_number"] == "0042"


def test_parse_keeps_only_what_is_certain() -> None:
    """An answer that is not four fields gives identification alone, an empty answer nothing."""
    assert parse_identification("MS01 v1.3") == {"identification": "MS01 v1.3"}
    assert parse_identification("a,b,c,d,e") == {"identification": "a,b,c,d,e"}
    assert parse_identification(" \n") == {}


def test_without_get_identification_the_default_returns_an_empty_dict() -> None:
    """A driver without get_identification reports nothing, and every call gets a dict of its own."""
    device = Plain()
    info = device.get_instrument_info()
    assert info == {}
    info["model"] = "changed"
    assert device.get_instrument_info() == {}
    assert not Plain.is_function_overwritten("get_instrument_info")


def test_the_default_splits_the_drivers_own_identification() -> None:
    """A released driver reports its instrument through its get_identification, without a change."""
    device = Identifying()
    assert device.get_instrument_info() == parse_identification(IDN)
    assert device.calls == 1
    assert Identifying(" Maker,M2 ").get_instrument_info() == {"identification": "Maker,M2"}


def test_the_default_never_breaks_on_an_old_get_identification() -> None:
    """An answer that is no str, or an empty one, gives {}."""
    for answer in (None, 42, b"Maker Inc,M100,SN0001,1.2.3", ["Maker Inc"], ""):
        assert Identifying(answer).get_instrument_info() == {}


def test_the_default_gives_an_empty_dict_when_get_identification_raises(capsys: pytest.CaptureFixture[str]) -> None:
    """A failing get_identification, e.g. before connect(), gives {} and one debug line instead of an error."""

    class Failing(EmptyDevice):
        def get_identification(self) -> str:
            msg = "port not open"
            raise ConnectionError(msg)

    assert Failing().get_instrument_info() == {}
    assert "Failing.get_identification() raised ConnectionError: port not open" in capsys.readouterr().out


def test_the_default_gives_an_empty_dict_when_the_debug_line_cannot_be_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A debug line that stdout cannot encode does not keep a failing get_identification from giving {}."""

    class Failing(EmptyDevice):
        def get_identification(self) -> str:
            msg = "\u043f\u043e\u0440\u0442 \u0437\u0430\u043a\u0440\u044b\u0442"  # "port closed" in Cyrillic
            raise ConnectionError(msg)

    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", stdout)

    assert Failing().get_instrument_info() == {}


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

    assert Channels().get_instrument_info() == {}
    assert calls == []
    assert Optional().get_instrument_info() == parse_identification(IDN)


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
    """An override that adds the calibration record keeps the identification keys; JSON round trip is equal."""
    info = Reporting().get_instrument_info()
    assert info["identification"] == IDN
    assert info["serial_number"] == "SN0001"
    assert json.loads(json.dumps(info)) == info
    assert isinstance(json.loads(json.dumps(info))["calibration"]["count"], int)
    assert info["extra"] == {"hardware_version": "B"}


def test_the_keys_and_that_every_key_is_optional() -> None:
    """InstrumentInfo has the keys of the session format plus extra, and a driver may leave out any of them."""
    keys = {"manufacturer", "model", "identification", "serial_number", "firmware_version", "calibration", "extra"}
    assert InstrumentInfo.__optional_keys__ == keys
    assert InstrumentInfo.__required_keys__ == frozenset()
    assert CalibrationInfo.__optional_keys__ == {"date", "due", "count", "note"}
    assert CalibrationInfo.__required_keys__ == frozenset()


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
                return {"model": "M100"}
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
        assert device.get_instrument_info() == {"model": "M100"}
        described = next(spec for spec in describe_commands(device) if spec.name == "get_instrument_info")
        assert (described.kind, described.reads) == ("read", "state")
    finally:
        del sys.modules["type_checking_driver"]
