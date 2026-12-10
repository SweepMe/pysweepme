"""Tests of get_device_info: the default of EmptyDevice, a driver's declared override and the DeviceInfo keys."""

from __future__ import annotations

import importlib.util
import json
import sys
import textwrap
from typing import TYPE_CHECKING

from pysweepme.commands import command, describe_commands
from pysweepme.device_info import CalibrationInfo, DeviceInfo
from pysweepme.EmptyDeviceClass import EmptyDevice

if TYPE_CHECKING:
    from pathlib import Path


class Plain(EmptyDevice):
    """An older driver without @command that does not override get_device_info."""

    def get_voltage(self) -> float:
        """Measure the voltage."""
        return 1.0


class Reporting(EmptyDevice):
    """A driver that declares its commands and reports its instrument."""

    @command(returns=("identification",), reads="state")
    def get_identification(self) -> str:
        """Return the raw identification."""
        return "Maker Inc,M100,SN0001,1.2.3"

    @command(returns=("device_info",), reads="state")
    def get_device_info(self) -> DeviceInfo:
        """Split the identification into the DeviceInfo keys."""
        manufacturer, model, serial_number, firmware_version = self.get_identification().split(",")
        return {
            "manufacturer": manufacturer,
            "model": model,
            "serial_number": serial_number,
            "firmware_version": firmware_version,
            "calibration": {"date": "2026-03-31", "due": "2027-03-31", "count": 7, "note": "CERT-0001"},
            "extra": {"hardware_version": "B"},
        }


def test_default_returns_an_empty_dict() -> None:
    """A driver that does not override get_device_info reports nothing, and every call gets a dict of its own."""
    device = Plain()
    info = device.get_device_info()
    assert info == {}
    info["model"] = "changed"
    assert device.get_device_info() == {}
    assert not Plain.is_function_overwritten("get_device_info")
    assert Reporting.is_function_overwritten("get_device_info")


def test_the_default_leaves_an_undeclared_driver_undeclared() -> None:
    """The default is not a @command, so a driver without @command still lists its own public methods only."""
    specs = describe_commands(Plain())
    assert [spec.name for spec in specs] == ["get_voltage"]
    assert specs[0].declared is False


def test_a_declared_override_is_a_state_reader() -> None:
    """A driver's own get_device_info, declared with @command, is listed as a reader of the instrument's state."""
    specs = {spec.name: spec for spec in describe_commands(Reporting())}
    assert set(specs) == {"get_identification", "get_device_info"}
    spec = specs["get_device_info"]
    assert (spec.kind, spec.returns, spec.reads, spec.declared) == ("read", ("device_info",), "state", True)


def test_device_info_is_ready_for_json() -> None:
    """The dictionary a driver returns goes into a JSON file unchanged and comes back equal."""
    info = Reporting().get_device_info()
    assert json.loads(json.dumps(info)) == info
    assert info["extra"] == {"hardware_version": "B"}
    assert isinstance(json.loads(json.dumps(info))["calibration"]["count"], int)


def test_every_key_is_optional() -> None:
    """DeviceInfo has the documented keys, and a driver may leave out any of them."""
    keys = {"manufacturer", "model", "serial_number", "firmware_version", "calibration", "extra"}
    assert DeviceInfo.__optional_keys__ == keys
    assert DeviceInfo.__required_keys__ == frozenset()
    assert CalibrationInfo.__optional_keys__ == {"date", "due", "count", "note"}
    assert CalibrationInfo.__required_keys__ == frozenset()


def test_a_driver_that_imports_device_info_for_type_checkers_only(tmp_path: Path) -> None:
    """A driver may import DeviceInfo under TYPE_CHECKING: it loads, and its override is described and called."""
    source = textwrap.dedent(
        '''
        from __future__ import annotations

        from typing import TYPE_CHECKING

        from pysweepme.commands import command
        from pysweepme.EmptyDeviceClass import EmptyDevice

        if TYPE_CHECKING:
            from pysweepme.device_info import DeviceInfo

        class Device(EmptyDevice):
            """A driver written as a separate module."""

            @command(returns=("device_info",), reads="state")
            def get_device_info(self) -> DeviceInfo:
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
        assert device.get_device_info() == {"model": "M100"}
        described = next(spec for spec in describe_commands(device) if spec.name == "get_device_info")
        assert (described.kind, described.reads) == ("read", "state")
    finally:
        del sys.modules["type_checking_driver"]
