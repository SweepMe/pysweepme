"""Tests for the write timeout of COM ports and the Prologix controller, with a serial port that is never opened."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import serial

from pysweepme.Ports import (
    SERIAL_MIN_WRITE_TIMEOUT,
    COMport,
    PrologixGPIBcontroller,
    WriteTimeoutError,
    get_serial_transmission_time,
    write_serial,
)

if TYPE_CHECKING:
    from typing_extensions import Buffer

RECONFIGURATIONS_TO_RAISE_AND_RESTORE = 2
"""A write that needs a longer write timeout sets it before and restores it after the write."""


class FakeOpenSerial(serial.Serial):
    """A real pyserial port object that acts as if it were open, without any operating system port.

    Writes are recorded, or raise a SerialTimeoutException like a port that accepts no data. Each reconfiguration
    that pyserial does when a setting of an open port changes is counted.
    """

    def __init__(self, port: str = "COM99") -> None:
        """Create the closed port object with the name port, then mark it open."""
        self.reconfigurations = 0
        self.written: list[bytes] = []
        self.write_timeouts_used: list[float | None] = []
        self.output_buffer_resets = 0
        self.blocked = False
        self.accepted_writes: int | None = None  # with a number, the writes after that many block
        super().__init__()
        self.port = port
        self.is_open = True

    def _reconfigure_port(self, *_args: object, **_kwargs: object) -> None:
        """Count the reconfiguration instead of applying the settings to an operating system port."""
        self.reconfigurations += 1

    def write(self, data: Buffer) -> int:
        """Record the data and the write timeout, or raise a write timeout if the port is blocked."""
        self.write_timeouts_used.append(self.write_timeout)
        if self.blocked or (self.accepted_writes is not None and len(self.written) >= self.accepted_writes):
            msg = "Write timeout"
            raise serial.SerialTimeoutException(msg)
        self.written.append(bytes(data))
        return len(self.written[-1])

    def reset_output_buffer(self) -> None:
        """Count the reset of the output buffer."""
        self.output_buffer_resets += 1

    def close(self) -> None:
        """Mark the port closed; there is no operating system port to close."""
        self.is_open = False


def make_com_port(timeout: float = 2) -> tuple[COMport, FakeOpenSerial]:
    """Create a COM port at 9600 baud whose fake serial port got the port properties as at opening."""
    port = COMport("COM99")
    fake_serial = FakeOpenSerial()
    port.port = fake_serial
    port.port_properties["timeout"] = timeout
    fake_serial.is_open = False  # refresh_port() runs before the port is opened
    port.refresh_port()
    fake_serial.is_open = True
    port.port_properties["open"] = True
    return port, fake_serial


@pytest.mark.parametrize(
    ("timeout", "expected"),
    [(2, SERIAL_MIN_WRITE_TIMEOUT), (0.1, SERIAL_MIN_WRITE_TIMEOUT), (12, 12)],
)
def test_opening_sets_write_timeout(timeout: float, expected: float) -> None:
    """The write timeout is the read timeout of the port, but at least the minimum write timeout."""
    _, fake_serial = make_com_port(timeout)

    assert fake_serial.write_timeout == expected
    assert fake_serial.reconfigurations == 0


@pytest.mark.parametrize(
    ("method", "cmd", "sent"),
    [("write", "*IDN?", b"*IDN?\n"), ("write_raw", b"\x01\x02", b"\x01\x02")],
)
def test_working_write_passes_without_reconfiguring(method: str, cmd: str | bytes, sent: bytes) -> None:
    """A short write that the port accepts is sent once, with the write timeout unchanged."""
    port, fake_serial = make_com_port()

    getattr(port, method)(cmd)

    assert fake_serial.written == [sent]
    assert fake_serial.write_timeouts_used == [SERIAL_MIN_WRITE_TIMEOUT]
    assert fake_serial.reconfigurations == 0


@pytest.mark.parametrize(("method", "cmd"), [("write", "*CLS"), ("write_raw", b"*CLS\n")])
def test_blocked_write_raises_write_timeout_error(method: str, cmd: str | bytes) -> None:
    """A write that the port does not accept raises the pysweepme error, and the unsent data is discarded."""
    port, fake_serial = make_com_port()
    fake_serial.blocked = True

    with pytest.raises(WriteTimeoutError, match=r"Port COM99 does not respond") as exc_info:
        getattr(port, method)(cmd)

    assert isinstance(exc_info.value, TimeoutError)
    assert isinstance(exc_info.value.__cause__, serial.SerialTimeoutException)
    assert exc_info.value.write_timeout == SERIAL_MIN_WRITE_TIMEOUT
    assert fake_serial.output_buffer_resets == 1
    assert fake_serial.is_open


def test_port_stays_usable_after_write_timeout() -> None:
    """After a write timeout, the next write is sent once the port accepts data again."""
    port, fake_serial = make_com_port()
    fake_serial.blocked = True
    with pytest.raises(WriteTimeoutError):
        port.write("*CLS")

    fake_serial.blocked = False
    port.write("*IDN?")

    assert fake_serial.written == [b"*IDN?\n"]
    assert fake_serial.write_timeout == SERIAL_MIN_WRITE_TIMEOUT


def test_large_block_gets_twice_its_transmission_time() -> None:
    """A block that takes longer to send than the write timeout allows gets twice its transmission time."""
    port, fake_serial = make_com_port()
    block = b"x" * 20_000  # about 21 s at 9600 baud with 10 bits per byte

    port.write_raw(block)

    expected = 2 * 20_000 * 10 / 9600
    assert fake_serial.write_timeouts_used == [pytest.approx(expected)]
    assert fake_serial.written == [block]
    assert fake_serial.write_timeout == SERIAL_MIN_WRITE_TIMEOUT  # restored after the write
    assert fake_serial.reconfigurations == RECONFIGURATIONS_TO_RAISE_AND_RESTORE


def test_large_block_timeout_restores_write_timeout() -> None:
    """A large block that is not accepted raises with the raised timeout, which is restored afterwards."""
    port, fake_serial = make_com_port()
    fake_serial.blocked = True

    with pytest.raises(WriteTimeoutError) as exc_info:
        port.write_raw(b"x" * 20_000)

    assert exc_info.value.write_timeout == pytest.approx(2 * 20_000 * 10 / 9600)
    assert fake_serial.write_timeout == SERIAL_MIN_WRITE_TIMEOUT


@pytest.mark.parametrize(
    ("bytesize", "parity", "stopbits", "bits_per_byte"),
    [(8, serial.PARITY_NONE, 1, 10), (7, serial.PARITY_EVEN, 1, 10), (8, serial.PARITY_ODD, 2, 12)],
)
def test_transmission_time_counts_start_parity_and_stop_bits(
    bytesize: int,
    parity: str,
    stopbits: float,
    bits_per_byte: int,
) -> None:
    """The transmission time uses the bits of the whole frame of each byte."""
    serial_port = serial.Serial(baudrate=1200, bytesize=bytesize, parity=parity, stopbits=stopbits)

    assert get_serial_transmission_time(serial_port, 120) == pytest.approx(120 * bits_per_byte / 1200)


def test_no_write_timeout_keeps_blocking_write() -> None:
    """Without a write timeout, write_serial() writes like pyserial and changes no setting."""
    fake_serial = FakeOpenSerial()
    fake_serial.write_timeout = None

    write_serial(fake_serial, b"x" * 20_000)

    assert fake_serial.write_timeouts_used == [None]
    assert fake_serial.write_timeout is None


def test_prologix_controller_write_timeout() -> None:
    """The Prologix controller sets the minimum write timeout and raises the pysweepme error for a blocked write."""
    controller = PrologixGPIBcontroller("COM99")
    assert controller.port.write_timeout == SERIAL_MIN_WRITE_TIMEOUT

    fake_serial = FakeOpenSerial()
    fake_serial.write_timeout = SERIAL_MIN_WRITE_TIMEOUT
    fake_serial.blocked = True
    controller.port = fake_serial

    with pytest.raises(WriteTimeoutError, match=r"Port COM99 does not respond"):
        controller.write("++ifc")


def make_prologix_controller() -> tuple[PrologixGPIBcontroller, FakeOpenSerial]:
    """Create a Prologix controller with a fake serial port and the port properties of the GPIB addresses 3 and 5."""
    controller = PrologixGPIBcontroller("COM99")
    fake_serial = FakeOpenSerial()
    fake_serial.write_timeout = SERIAL_MIN_WRITE_TIMEOUT
    controller.port = fake_serial
    controller.ID_port_properties = {"3": {"encoding": "latin-1"}, "5": {"encoding": "latin-1"}}
    return controller, fake_serial


def test_prologix_sends_address_once() -> None:
    """The GPIB address is sent before the first command to an address only."""
    controller, fake_serial = make_prologix_controller()

    controller.write("*IDN?", "5")
    controller.write("*IDN?", "5")

    assert fake_serial.written == [b"++addr 5\n", b"*IDN?\n", b"*IDN?\n"]


@pytest.mark.parametrize("previous_address", [None, "3"])
def test_prologix_resends_address_after_address_write_timeout(previous_address: str | None) -> None:
    """If writing '++addr' times out, the next command to that or the previous address sends '++addr' again."""
    controller, fake_serial = make_prologix_controller()
    if previous_address is not None:
        controller.write("*CLS", previous_address)
    fake_serial.written.clear()

    fake_serial.blocked = True
    with pytest.raises(WriteTimeoutError):
        controller.write("*IDN?", "5")
    fake_serial.blocked = False

    controller.write("*IDN?", "5")
    if previous_address is not None:
        controller.write("*CLS", previous_address)

    expected = [b"++addr 5\n", b"*IDN?\n"]
    if previous_address is not None:
        expected += [f"++addr {previous_address}\n".encode(), b"*CLS\n"]
    assert fake_serial.written == expected


def test_prologix_resends_address_after_command_write_timeout() -> None:
    """If only the command times out, '++addr' is sent again, as the discarded output may have held it."""
    controller, fake_serial = make_prologix_controller()
    fake_serial.accepted_writes = 1  # '++addr 5' passes, the command blocks

    with pytest.raises(WriteTimeoutError):
        controller.write("*IDN?", "5")
    fake_serial.accepted_writes = None

    controller.write("*IDN?", "5")

    assert fake_serial.written == [b"++addr 5\n", b"++addr 5\n", b"*IDN?\n"]
