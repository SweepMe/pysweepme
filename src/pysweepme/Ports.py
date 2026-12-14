# The MIT License

# Copyright (c) 2021-2022 SweepMe! GmbH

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
from __future__ import annotations

import contextlib
import re
import socket
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, TypedDict, final

import psutil

from .ErrorMessage import debug, error

if TYPE_CHECKING:
    from types import TracebackType

# import subprocess  # needed for TCPIP to find IP addresses

try:
    import serial
    import serial.rs485
    import serial.tools.list_ports
except:
    pass

with contextlib.suppress(Exception):
    import pyvisa


def get_debug_info():
    return pyvisa.util.get_debug_info(to_screen=False)


def get_porttypes() -> list[str]:
    """Returns a list of all supported port types."""
    return list(port_types.keys())


def get_resources(keys: list[str] | None) -> list[str]:
    """Returns all resource strings for the given list of port type string.

    Args:
        keys: List of port type strings, e.g. ["GPIB", "COM"]. If None, all port types are used.
    """
    resources = []
    if keys is None:
        keys = get_porttypes()
    for key in keys:
        resources += port_types[key].find_resources()

    return resources


def open_resourcemanager(visafile_path: str = "") -> pyvisa.ResourceManager | None:
    """Returns an open resource manager instance."""
    rm = None

    if visafile_path == "":
        possible_visa_paths = [
            # default path:
            "",
            # standard forwarding visa dll:
            "C:\\Windows\\System32\\visa32.dll",
            # Agilent visa runtime:
            "C:\\Program Files (x86)\\IVI Foundation\\VISA\\WinNT\\agvisa\\agbin\\visa32.dll",
            # RSvisa runtime:
            "C:\\Program Files (x86)\\IVI Foundation\\VISA\\WinNT\\RsVisa\\bin\\visa32.dll",
        ]

        for visa_path in possible_visa_paths:
            try:
                rm = pyvisa.ResourceManager(visa_path)
                break
            except:
                continue

    else:
        try:
            rm = pyvisa.ResourceManager(visafile_path)
        except:
            error(
                f"Creating resource manager from visa dll file '{visafile_path}' failed.",
            )

    return rm


def close_resourcemanager() -> None:
    """Closes the current resource manager instance."""
    try:
        if rm is not None:
            rm.close()
    except:
        error()


def get_resourcemanager() -> pyvisa.ResourceManager | None:
    """Returns and open resource manager object."""
    # first, we have to figure out whether rm is open or closed
    # of open session is a handle, otherwise an error is raised
    # if rm is closed, we have to renew the resource manager
    # to finally return a useful object
    global rm

    needs_open = True
    if isinstance(rm, pyvisa.ResourceManager):
        try:
            # if object exists the resource manager is open
            rm.session  # noqa: B018  - this is a property, and accessing it actually performs validation in pyvisa
            needs_open = False
        except pyvisa.errors.InvalidSession:
            needs_open = True

    if needs_open:
        rm = open_resourcemanager()

    return rm


def is_resourcemanager() -> bool:
    """Check whether there is a resource manager instance."""
    return "rm" in globals()


def is_IP(port_str: str) -> tuple[bool, str, int]:
    """Check whether the given string is an IP address with port.

    Args:
        port_str: The string to check.

    Returns:
        is_ip: True if the string is an IP address with port, False otherwise.
        ip: The IP address if the string is an IP address with port, empty string otherwise.
        port: The port if the string is an IP address with port, -1 otherwise.
    """
    error_response = (False, "", -1)
    port_str = port_str.strip()
    result = re.search(r"(\d{1,3}).(\d{1,3}).(\d{1,3}).(\d{1,3}):(\d{1,5})", port_str)

    if not result:
        return error_response

    for i in range(1, 5):
        if int(result.group(i)) <= 255:
            continue
        return error_response

    if not 0 < int(result.group(5)) <= 65535:
        return error_response

    ip = ".".join([result.group(i) for i in range(1, 5)])
    host = int(result.group(5))

    return True, ip, host


def get_port(ID: str, properties: PortProperties | None = None) -> Port | bool:
    """Returns an open port object for the given ID and port properties."""
    port: Port

    if ID.startswith("GPIB"):
        try:
            port = GPIBport(ID)
        except:
            error(f"Ports: Cannot create GPIB port object for {ID}")
            return False
    # TODO: Prologix can be removed here, if ID does not start with Prologix anymore
    elif ID.startswith("PXI"):
        try:
            port = PXIport(ID)
        except:
            error(f"Ports: Cannot create PXI port object for {ID}")
            return False

    elif ID.startswith("ASRL"):
        try:
            port = ASRLport(ID)
        except:
            error(f"Ports: Cannot create ASRL port object for {ID}")
            return False

    elif ID.startswith("TCPIP"):
        try:
            port = TCPIPport(ID)
        except:
            error(f"Ports: Cannot create TCPIP port object for {ID}")
            return False

    elif ID.startswith("COM"):
        try:
            port = COMport(ID)
        except:
            error(f"Ports: Cannot create COM port object for {ID}")
            return False

    elif ID.startswith("SOCKET") or is_IP(ID)[0]:
        # currently this works only if the ID is a valid IP address with port, otherwise it will fail
        try:
            port = SOCKETport(ID)
        except Exception:
            error(f"Ports: Cannot create Socket port object for {ID}")

    elif ID.startswith(("USB", "USBTMC")):
        try:
            port = USBTMCport(ID)
        except:
            error(f"Ports: Cannot create USBTMC port object for {ID}")
            return False

    else:
        error(
            f"Ports: Cannot create port object for {ID} as port type is not defined.",
        )
        return False

    # make sure the initial parameters are set
    port.initialize_port_properties()

    # here default properties are overwritten by specifications given in the DeviceClass
    # only overwrite by the DeviceClass which opens the port to allow to alter the properties further in open()
    if properties is not None:
        port.port_properties.update(properties)

    # port is checked if being open and if not, port is opened
    if port.port_properties["open"] is False:
        # in open(), port_properties can further be changed by global PortDialog settings
        port.open()

    if port.port_properties["clear"]:
        port.clear()

    return port


def close_port(port: Port) -> None:
    """Close the given port object if it is open."""
    if port.port_properties["open"]:
        port.close()


class PortType:
    """base class for any port type such as GPIB, COM, USBTMC, etc."""

    GUIproperties: dict[str, object] = {}

    properties: PortProperties = {
        "VID": "",  # currently unused
        "PID": "",  # currently unused
        "RegID": "",  # currently unused
        "Manufacturer": "",  # currently unused
        "Product": "",  # currently unused
        "Description": "",  # currently unused
        "identification": "",  # String returned by the instrument
        "query": "",  # unused
        "Exception": True,  # throws exception if no response by port
        "EOL": "\n",
        "EOLwrite": None,
        "EOLread": None,
        "timeout": 2,
        "delay": 0.0,
        "rstrip": True,
        "debug": False,
        "clear": True,
    }

    def __init__(self) -> None:
        self.ports: dict[str, Port] = {}

    def find_resources(self) -> list[str]:
        """Finds all resources for this port type."""
        return self.find_resources_internal()

    def find_resources_internal(self) -> list[str]:
        """Function to be overwritten by each port type to define how to find resources for this port type."""
        return []

    def add_port(self, ID: str) -> None:
        pass


class COM(PortType):
    GUIproperties = {
        "baudrate": [
            "50",
            "75",
            "110",
            "134",
            "150",
            "200",
            "300",
            "600",
            "1200",
            "1800",
            "2400",
            "4800",
            "9600",
            "19200",
            "38400",
            "57600",
            "115200",
        ][::-1],
        "terminator": [r"\n", r"\r", r"\r\n", r"\n\r"],
        "parity": ["N", "O", "E", "M", "S"],
    }

    properties = PortType.properties

    properties.update(
        {
            "baudrate": 9600,
            "bytesize": 8,
            "parity": "N",
            "stopbits": 1,
            "xonxoff": False,
            "rtscts": False,
            "dsrdtr": False,
            "rts": True,
            "dtr": True,
            "raw_write": False,
            "raw_read": False,
            "encoding": "latin-1",
        },
    )

    def __init__(self) -> None:
        super().__init__()

    def find_resources_internal(self) -> list[str]:
        resources = []

        # we list all prologix com port addresses to exclude them from the com port resources
        prologix_addresses = [controller.get_address() for controller in get_prologix_controllers()]

        try:
            for ID in serial.tools.list_ports.comports():
                id_str = str(ID.device).split(" ")[0]

                if id_str not in prologix_addresses:
                    resources.append(id_str)

        except:
            error("Error during finding COM ports.")

        return resources


class GPIB(PortType):
    properties = PortType.properties

    properties.update(
        {
            "GPIB_EOLwrite": None,
            "GPIB_EOLread": None,
        },
    )

    def __init__(self) -> None:
        super().__init__()

    def find_resources_internal(self) -> list[str]:
        """Finds all GPIB resources, including Prologix controllers if they are used."""
        resources = []

        # check whether Prologix controller is used
        for controller in get_prologix_controllers():
            resources += controller.list_resources()

        # get visa resources
        _rm = get_resourcemanager()
        if _rm is not None:
            resources += _rm.list_resources("GPIB?*")

            # one has to remove Interfaces such as ('GPIB0::INTFC',)
            resources = [x for x in resources if "INTFC" not in x]

        return resources


class PXI(PortType):
    properties = PortType.properties

    properties.update({})

    def __init__(self) -> None:
        super().__init__()

    def find_resources_internal(self) -> list[str]:
        resources: list[str] = []

        # get visa resources
        _rm = get_resourcemanager()
        if _rm is not None:
            resources += _rm.list_resources("PXI?*")

            # one has to remove Interfaces such as ('GPIB0::INTFC',)
            resources = [x for x in resources if "INTFC" not in x]

        return resources


class ASRL(PortType):
    properties = PortType.properties

    properties.update(
        {
            "baudrate": 9600,
            "bytesize": 8,
            "stopbits": 1,
            "parity": "N",
            # "flow_control" : 2,
        },
    )

    def __init__(self) -> None:
        super().__init__()

    def find_resources_internal(self) -> list[str]:
        resources: list[str] = []

        _rm = get_resourcemanager()
        if _rm is not None:
            resources += _rm.list_resources("ASRL?*")

        return resources


class USBdevice:
    # created in order to collect all properties in one object

    def __init__(self) -> None:
        self.properties: dict[str, object] = {}

        for name in (
            "Availability",
            "Caption",
            "ClassGuid",
            "ConfigManagerUserConfig",
            "CreationClassName",
            "Description",
            "DeviceID",
            "ErrorCleared",
            "ErrorDescription",
            "InstallDate",
            "LastErrorCode",
            "Manufacturer",
            "Name",
            "PNPDeviceID",
            "PowerManagementCapabilities",
            "PowerManagementSupported",
            "Service",
            "Status",
            "StatusInfo",
            "SystemCreationClassName",
            "SystemName",
        ):
            self.properties[name] = None


class USBTMC(PortType):
    properties = PortType.properties

    def __init__(self) -> None:
        super().__init__()

    def find_resources_internal(self) -> list[str]:
        resources: list[str] = []

        _rm = get_resourcemanager()
        if _rm is not None:
            resources += _rm.list_resources("USB?*")

        return resources


class TCPIP(PortType):
    properties = PortType.properties

    properties.update(
        {
            "fixed_port": "",  # In case the instrument communicates always on the same standard port
            "TCPIP_EOLwrite": None,
            "TCPIP_EOLread": None,
        },
    )

    def __init__(self) -> None:
        """Initialize the TCPIP port type."""
        super().__init__()

    def find_resources_internal(self) -> list[str]:
        resources = []

        _rm = get_resourcemanager()
        if _rm is not None:
            resources += list(_rm.list_resources("TCPIP?*"))

        return resources


class SOCKET(PortType):
    properties = PortType.properties
    properties.update(
        {
            "fixed_port": "",  # In case the instrument communicates always on the same standard port
            "encoding": "latin-1",
            "SOCKET_EOLwrite": None,
            "SOCKET_EOLread": None,
        },
    )

    def find_resources_internal(self) -> list[str]:
        """Find IPv4 addresses."""
        connections = psutil.net_connections()
        # For UNIX type sockets, conn.laddr will contain a path tuple instead of IP / Port.
        # Therefore, we must ensure that conn.laddr is actually of the type psutil._ntuples.addr
        return [
            f"{conn.laddr.ip}:{conn.laddr.port}"
            for conn in connections
            if conn.status == "LISTEN"
            and isinstance(conn.laddr, psutil._ntuples.addr)  # noqa: SLF001
            and conn.laddr.ip != "0.0.0.0"  # noqa: S104 (false positive)
            and not conn.laddr.ip.startswith("::")
        ]


class PortProperties(TypedDict, total=False):
    """TypedDict for the port properties. This is used for type hinting and documentation purposes."""

    type: str
    active: bool
    open: bool
    clear: bool
    Name: str
    NrDevices: int
    debug: bool
    ID: str
    rstrip: bool
    raw_read: bool
    raw_write: bool
    timeout: float | int
    delay: float | int
    GPIB_EOLwrite: str | None
    GPIB_EOLread: str | None
    EOLwrite: str | None
    baudrate: int
    bytesize: int
    stopbits: int
    parity: str
    TCPIP_EOLwrite: str | None
    TCPIP_EOLread: str | None
    fixed_port: int | str
    SOCKET_EOLwrite: str | None
    SOCKET_EOLread: str | None
    encoding: str
    xonxoff: bool
    rtscts: bool
    dsrdtr: bool
    rts: bool
    dtr: bool
    Exception: bool
    VID: str
    PID: str
    RegID: str
    Manufacturer: str
    Product: str
    Description: str
    identification: str
    EOLread: str | None
    EOL: str
    query: str  # ?
    resource: str  # the resource string of the port, e.g. 'GPIB0::1::INSTR'


class IncompleteMessageError(TimeoutError):
    """Raised if the requested bytes do not arrive before the timeout.

    It is raised by Port.read_bytes() and, on COM ports, by Port.read(digits). The bytes received so far cannot be
    read again. They are available as 'received' and shown in the message.
    """

    max_shown_bytes = 256
    """Maximum number of received bytes that are shown in the message."""

    def __init__(self, port_id: str, received: bytes, count: int, *, break_on_termchar: bool = False) -> None:
        """Create the error with the received bytes and the number of bytes that were requested."""
        self.received = received
        self.count = count

        shown = repr(received[: self.max_shown_bytes])
        if len(received) > self.max_shown_bytes:
            shown += f" ... ({len(received)} bytes in total)"
        end_of_message = " and no end of message" if break_on_termchar else ""
        msg = (
            f"Incomplete message from port {port_id}: received {len(received)} of {count} bytes{end_of_message} "
            f"before the timeout: {shown}"
        )
        super().__init__(msg)


class WriteTimeoutError(TimeoutError):
    """Raised if a serial port does not accept the written data within its write timeout.

    This happens, e.g., if hardware flow control holds the data back or nothing receives it at the other end. The
    unsent rest of the data is discarded and the port stays open.
    """

    def __init__(self, port_type: str, port_id: str, count: int, write_timeout: float) -> None:
        """Create the error with the number of bytes to write and the write timeout in s."""
        self.count = count
        self.write_timeout = write_timeout

        msg = (
            f"Port '{port_type}' with ID '{port_id}' does not respond: writing {count} bytes did not finish within "
            f"{write_timeout:g} s.\nCheck the connection and the port properties, e.g. baudrate and flow control "
            f"(rtscts, xonxoff, dsrdtr)."
        )
        super().__init__(msg)


SERIAL_MIN_WRITE_TIMEOUT = 5.0
"""Minimum time in s that a serial port may take to accept a write before a WriteTimeoutError is raised."""


def get_serial_transmission_time(serial_port: serial.Serial, count: int) -> float:
    """Return the time in s that sending count bytes takes at the baudrate and frame format of serial_port."""
    parity_bits = 0 if serial_port.parity == serial.PARITY_NONE else 1
    bits_per_byte = 1 + serial_port.bytesize + parity_bits + serial_port.stopbits  # 1 is the start bit
    return count * bits_per_byte / serial_port.baudrate


def write_serial(serial_port: serial.Serial, data: bytes, port_type: str, port_id: str) -> None:
    """Write data to a pyserial port and raise a WriteTimeoutError if it is not accepted in time.

    The write timeout set on serial_port is raised for this write to twice the transmission time of data if that is
    longer, so that a large block at a low baudrate does not time out. Setting the write timeout of an open port
    reconfigures the port, so short writes keep it unchanged. Without a write timeout (None), it blocks as pyserial
    does. After a timeout, the unsent rest of data is discarded and the port stays open.

    Args:
        serial_port: The open pyserial port.
        data: The bytes to write.
        port_type: The port type shown in the error message, e.g. "COM".
        port_id: The port ID shown in the error message, e.g. "COM3".
    """
    write_timeout = serial_port.write_timeout
    needed_timeout = write_timeout
    if write_timeout:
        needed_timeout = max(write_timeout, 2 * get_serial_transmission_time(serial_port, len(data)))
        if needed_timeout > write_timeout:
            serial_port.write_timeout = needed_timeout

    try:
        serial_port.write(data)
    except serial.SerialTimeoutException as exc:
        with contextlib.suppress(serial.SerialException):
            serial_port.reset_output_buffer()
        raise WriteTimeoutError(port_type, port_id, len(data), float(needed_timeout or 0)) from exc
    finally:
        if needed_timeout != write_timeout:
            with contextlib.suppress(serial.SerialException):
                serial_port.write_timeout = write_timeout


class MessageLengthError(ValueError):
    """Raised by Port.read(digits) on COM ports if decoding or stripping changed the length of the message.

    All digits bytes arrived, but the returned message is shorter, e.g. because rstrip removed binary bytes that look
    like whitespace. The message before and after are available as 'received' and 'answer'.
    """

    def __init__(self, port_id: str, received: str | bytes, answer: str | bytes, digits: int) -> None:
        """Create the error with the message before and after decoding and stripping."""
        self.received = received
        self.answer = answer
        self.digits = digits

        msg = (
            f"Message from port {port_id} has {len(answer)} instead of {digits} characters after decoding and "
            f"stripping: received {received!r}, returned {answer!r}. To keep every byte, set the port property "
            f"'rstrip' to False or use read_bytes()."
        )
        super().__init__(msg)


class TraceEvent(TypedDict):
    """A single port I/O event emitted to trace subscribers.

    Fields:
        t: ``time.time()`` at emission (after the I/O attempt).
        direction: The public method that did the I/O: ``"write"``, ``"read"``, ``"write_raw"``, ``"read_raw"`` or
            ``"read_bytes"``.
        payload: For ``write``/``read`` events this is the ``str`` command sent or response received (post ``rstrip``
            for reads). For the raw events it is the ``bytes`` sent or received (or whatever object the device
            returned).
        port: The resource string of the port (``port_ID``).
        ok: ``False`` when the underlying I/O raised — the event is still emitted, so consumers can show errors.
        err: ``str(exception)`` when ``ok`` is ``False``, else ``None``.
    """

    t: float
    direction: str
    payload: object  # str | bytes | object — kept loose so subclasses can emit non-str payloads.
    port: str
    ok: bool
    err: str | None


TraceCallback = Callable[[TraceEvent], None]


@final
class _TracedIO:
    """One call of a public I/O method of a Port, reported to the trace subscribers of the port when the call ends.

    Used as ``with self._traced(direction, payload) as call:``. A read sets ``call.payload`` to what it received. An
    exception raised in the block is reported with ``ok=False`` and its text, and then propagates.
    """

    __slots__ = ("_emit", "direction", "payload")

    def __init__(self, emit: Callable[..., None], direction: str, payload: object) -> None:
        """Keep the emit method of the port, the direction and the payload known so far."""
        self._emit = emit
        self.direction = direction
        self.payload = payload

    def __enter__(self) -> _TracedIO:
        """Return this call, so that a read can set the payload it received."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Report the call, failed if an exception is propagating; the exception is not suppressed."""
        self._emit(self.direction, self.payload, ok=exc is None, err=None if exc is None else str(exc))


class Port:
    """base class for any port."""

    # Subscribers receive a TraceEvent for every I/O on this port. Without subscribers, a call costs a small _TracedIO
    # and one truthiness check, and no event is built. Subscribing replaces the tuple instead of changing it: the empty
    # class-level default is never shared by two ports, it serves subclasses that bypass __init__ as well, and a
    # callback that unsubscribes while the tuple is iterated does not disturb the iteration.
    _trace_subscribers: tuple[TraceCallback, ...] = ()

    def __init__(self, ID: str) -> None:
        self.port: object = None
        self.port_ID: str = ID
        self.port_properties: PortProperties = {
            # The Port Type, e.g. "COM", "GPIB"
            "type": type(self).__name__[:-4],  # removing "port" from the end of the port
            # Do not use active
            "active": True,
            # Whether the port is currently opened
            "open": False,
            # If the port shall be cleared at the beginning of a measurement (after it is opened)
            "clear": True,
            # Do not use Name
            "Name": "",
            # Deprecated, use device_communication instead
            "NrDevices": 0,
            # Enable debugging output for the port
            "debug": False,
            # String identifying the port to open 'COM3', 'GPIB0::1::INSTR', ...
            "ID": self.port_ID,
        }
        self.port_type: type[PortType] | None = None
        self.initialize_port_properties()

        self.actualwritetime = time.perf_counter()

    def __del__(self) -> None:
        pass

    def initialize_port_properties(self) -> None:
        """Initialize the port properties with the default properties of the PortType."""
        # we need to know the PortType Object
        self.port_type = type(port_types[self.port_properties["type"]])

        # we have to overwrite with the properties of the Port_type
        self.update_properties(self.port_type.properties)

        # in case any port like to do something special, it has the chance now
        self.initialize_port_properties_internal()

    def initialize_port_properties_internal(self) -> None:
        """Function to be overwritten by each port to define special default properties."""

    def update_properties(self, properties: PortProperties | None = None) -> None:
        """Update the port properties with the given properties."""
        if properties is None:
            properties = {}
        self.port_properties.update(properties)

    def set_logging(self, state: bool | int | str) -> None:
        self.port_properties["debug"] = bool(state)

    def get_logging(self) -> bool:
        return bool(self.port_properties["debug"])

    def get_identification(self) -> str:
        return "not available"

    def open(self) -> None:
        self.open_internal()

        self.port_properties["open"] = True

    def open_internal(self) -> None:
        pass

    def close(self) -> None:
        self.close_internal()

        self.port_properties["open"] = False

    def close_internal(self) -> None:
        pass

    def clear(self) -> None:
        """Clears the port, can have different meaning depending on each port."""
        self.clear_internal()

    def clear_internal(self) -> None:
        """Function to be overwritten by each port to device what is done during clear."""

    def debug(self, msg: str) -> None:
        """Print debug information for the port."""
        debug(f"{self.port_properties['ID']} {msg}")

    def subscribe_trace(self, callback: TraceCallback) -> None:
        """Register ``callback`` to receive a ``TraceEvent`` for every I/O on this port.

        Subscribers are invoked synchronously when the write/read ends, also when it raises, so failed I/O is reported
        too (with ``ok=False``). A callback already in the subscriber list is not registered twice. A callback that
        raises is unsubscribed and the failure logged via ``ErrorMessage.error``, so a broken listener can neither
        interrupt the driver nor fail again on every following I/O; subscribe again once it is healthy.
        """
        if callback not in self._trace_subscribers:
            self._trace_subscribers = (*self._trace_subscribers, callback)

    def unsubscribe_trace(self, callback: TraceCallback) -> None:
        """Unregister a previously-subscribed ``callback``. No-op if not registered."""
        if callback in self._trace_subscribers:
            self._trace_subscribers = tuple(cb for cb in self._trace_subscribers if cb != callback)

    def _traced(self, direction: str, payload: object) -> _TracedIO:
        """Return the context of one public I/O call, which reports the call to the trace subscribers when it ends.

        Args:
            direction: The public method doing the I/O, e.g. "write"; becomes the direction of the TraceEvent.
            payload: What is sent. A read passes an empty payload and sets what it received.
        """
        return _TracedIO(self._emit_trace, direction, payload)

    def _emit_trace(
        self,
        direction: str,
        payload: object,
        *,
        ok: bool = True,
        err: str | None = None,
    ) -> None:
        """Fan a trace event out to all subscribers; without subscribers, return before an event is built."""
        if not self._trace_subscribers:
            return
        event: TraceEvent = {
            "t": time.time(),
            "direction": direction,
            "payload": payload,
            "port": str(self.port_properties.get("ID", "")),
            "ok": ok,
            "err": err,
        }
        # the tuple is replaced, never changed, so a callback can safely unsubscribe itself
        for cb in self._trace_subscribers:
            try:
                cb(event)
            except Exception:  # noqa: BLE001, PERF203 — a listener bug must not crash the driver or skip others
                # Drop the offending subscriber instead of keeping it. A subscriber that raises once almost always
                # raises every time — the common case is a GUI consumer whose underlying widget was destroyed while
                # still subscribed. Keeping it registered turned one dead listener into a traceback per read and per
                # write for the rest of the measurement, drowning the debug log.
                self.unsubscribe_trace(cb)
                error(
                    f"Port trace subscriber for {self.port_ID} raised and was unsubscribed. "
                    f"Re-subscribe once the consumer is healthy again.",
                )

    def write(self, cmd: str) -> None:
        """Write a command via a port."""
        if self.port_properties["debug"]:
            self.debug(f"write: {cmd!r}")

        if cmd != "":
            with self._traced("write", cmd):
                self.write_internal(cmd)

    def write_internal(self, cmd: str) -> None:
        """Function to be overwritten by each port to define how to write a command."""

    def write_raw(self, cmd: bytes | bytearray | memoryview) -> None:
        """Write bytes via a port unchanged, i.e. without encoding and without appending a terminator.

        The write delay of the port type is kept. Like read_raw(), it is not supported for PXI ports and GPIB ports via
        a Prologix controller.

        Args:
            cmd: The bytes to send, as bytes, bytearray or memoryview, which is converted to bytes so that every port
                type receives the same. Empty commands are skipped like in write(). Any other type raises a TypeError,
                including str, because raw writing does not guess an encoding. Encode a str first, or use write() to
                send text with the terminator of the port.
        """
        if not isinstance(cmd, (bytes, bytearray, memoryview)):
            msg = (
                f"write_raw() sends bytes unchanged and does not accept {type(cmd).__name__}. "
                f"Pass bytes, bytearray or memoryview, or use write() to send text."
            )
            raise TypeError(msg)
        cmd = bytes(cmd)

        if self.port_properties["debug"]:
            self.debug(f"write_raw: {cmd!r}")

        if cmd:
            with self._traced("write_raw", cmd):
                self.write_raw_internal(cmd)

    def write_raw_internal(self, cmd: bytes) -> None:
        """Function to be overwritten by each port to define how to write bytes unchanged."""
        msg = (
            f"Writing raw data is not implemented for port type {self.port_properties['type']}. "
            f"The port class must overwrite write_raw_internal()."
        )
        raise NotImplementedError(msg)

    def read(self, digits=0) -> str:
        """Read one message from a port and decode it.

        Args:
            digits: Its meaning differs between the port types: COM ports read digits bytes, SOCKET ports stop after
                digits bytes or the read terminator, and VISA ports ignore it. On COM ports, a message that is not
                digits long raises an IncompleteMessageError if fewer bytes arrived in time, or a MessageLengthError
                if decoding or stripping shortened it, unless the port property 'Exception' is False. To read a
                number of bytes without decoding and stripping, use read_bytes().
        """
        with self._traced("read", "") as call:
            answer = self.read_internal(digits)
            received = answer

            # with 'raw_read', everything should be returned.
            if self.port_properties["rstrip"] and not self.port_properties["raw_read"]:
                answer = answer.rstrip()
            call.payload = answer

            if self.port_properties["debug"] and isinstance(self.port_properties["ID"], str):
                debug(" ".join([self.port_properties["ID"], "read:", repr(answer)]))

            self.check_read_length(digits, received, answer)

        # each port must decide on its own whether an empty string is a timeout error or not
        # if answer == "" and self.port_properties["Exception"] == True:
        # raise Exception('Port \'%s\' with ID \'%s\' does not respond. Check port properties, e.g. '
        #                 'timeout, EOL,..' % (self.port_properties["type"],self.port_properties["ID"]) )

        return answer

    def read_internal(self, digits: int) -> str:
        """Function to be overwritten by each port to define how to read a command."""
        return ""

    def check_read_length(self, digits: int, received: str | bytes, answer: str | bytes) -> None:
        """Function to be overwritten by ports whose read(digits) reads a number of bytes, to check the answer."""

    def read_raw(self, digits: int = 0) -> bytes:
        """Read one message from a port without decoding it and without stripping anything.

        This corresponds to read_raw() of pyvisa. A message ends with the read terminator of the port, which is
        included in the returned bytes. On VISA ports (GPIB, ASRL, USBTMC, TCPIP), it also ends with the end of
        message signalled by the bus (END/EOI). COM and SOCKET ports have no such signal and need a read terminator.
        If the end of the message does not arrive in time, a timeout error is raised: pyvisa.errors.VisaIOError on
        VISA ports and TimeoutError on COM and SOCKET ports.

        PXI ports, whose resources are register-based, and GPIB ports via a Prologix controller do not support raw
        I/O and raise a NotImplementedError.

        To read a given number of bytes, use read_bytes().

        Args:
            digits: Kept for existing drivers: for digits > 0, read_bytes(digits) is returned instead of a message.

        Returns:
            The bytes as received.
        """
        if digits > 0:
            # returned before the trace event of read_raw(), so that this is reported once, as the read_bytes() it is
            return self.read_bytes(digits)

        with self._traced("read_raw", b"") as call:
            answer = self.read_raw_internal()
            call.payload = answer

        if self.port_properties["debug"] and isinstance(self.port_properties["ID"], str):
            debug(" ".join([self.port_properties["ID"], "read_raw:", repr(answer)]))

        return answer

    def read_raw_internal(self) -> bytes:
        """Function to be overwritten by each port to define how to read one message without decoding."""
        msg = (
            f"Reading raw data is not implemented for port type {self.port_properties['type']}. "
            f"The port class must overwrite read_raw_internal()."
        )
        raise NotImplementedError(msg)

    def read_bytes(self, count: int, *, break_on_termchar: bool = False) -> bytes:
        """Read count bytes from a port without decoding them.

        This corresponds to read_bytes() of pyvisa. By default, the read terminator and the end of a message have no
        meaning: reading continues until count bytes have arrived, and further bytes stay for the next read. With
        break_on_termchar, reading also stops after the read terminator or, on VISA ports, at the end of a message
        signalled by the bus (END/EOI), so that fewer bytes can be returned. For count <= 0, nothing is read.

        PXI ports, whose resources are register-based, and GPIB ports via a Prologix controller do not support raw
        I/O and raise a NotImplementedError.

        Args:
            count: Number of bytes to read.
            break_on_termchar: Whether to stop also after the read terminator or at the end of a message.

        Returns:
            The bytes as received.

        Raises:
            IncompleteMessageError: If the bytes, or with break_on_termchar the end of the message, do not arrive in
                time. It is a TimeoutError and contains the bytes received so far.
        """
        answer = b""
        if count > 0:
            with self._traced("read_bytes", b"") as call:
                answer = self.read_bytes_internal(count, break_on_termchar=break_on_termchar)
                call.payload = answer

        if self.port_properties["debug"] and isinstance(self.port_properties["ID"], str):
            debug(" ".join([self.port_properties["ID"], "read_bytes:", repr(answer)]))

        return answer

    def read_bytes_internal(self, count: int, *, break_on_termchar: bool) -> bytes:
        """Function to be overwritten by each port to define how to read count bytes without decoding."""
        msg = (
            f"Reading bytes is not implemented for port type {self.port_properties['type']}. "
            f"The port class must overwrite read_bytes_internal()."
        )
        raise NotImplementedError(msg)

    def query(self, cmd: str, digits: int = 0) -> str:
        """Write a command to the port and read the response."""
        self.write(cmd)
        return self.read(digits=digits)


class VISAport(Port):
    """Base class of the ports whose port object is a pyvisa resource, sharing their raw I/O.

    It is not a port type of its own and is not instantiated directly.
    """

    def write_raw_internal(self, cmd: bytes) -> None:
        """Send the bytes unchanged, without the write termination of the resource."""
        self.message_based_resource().write_raw(cmd)

    def read_raw_internal(self) -> bytes:
        """Read one message up to END or the read termination, which is kept."""
        return self.message_based_resource().read_raw()

    def read_bytes_internal(self, count: int, *, break_on_termchar: bool) -> bytes:
        """Read count bytes in the same way as read_bytes() of pyvisa, but keep the bytes received before a timeout.

        pyvisa discards them when it raises the timeout error, so its loop is repeated here. Bytes of the low-level
        read that times out are discarded by pyvisa as well, so only bytes of completed low-level reads are kept.
        """
        resource = self.message_based_resource()
        status_code = pyvisa.constants.StatusCode
        received = bytearray()

        with resource.ignore_warning(status_code.success_device_not_present, status_code.success_max_count_read):
            try:
                while len(received) < count:
                    size = min(resource.chunk_size, count - len(received))
                    chunk, status = resource.visalib.read(resource.session, size)
                    received.extend(chunk)
                    if break_on_termchar and status in (
                        status_code.success,
                        status_code.success_termination_character_read,
                    ):
                        break
            except pyvisa.errors.VisaIOError as exc:
                if exc.error_code != status_code.error_timeout:
                    raise
                port_id = self.port_properties["ID"]
                raise IncompleteMessageError(
                    port_id,
                    bytes(received),
                    count,
                    break_on_termchar=break_on_termchar,
                ) from exc

        return bytes(received)

    def message_based_resource(self) -> pyvisa.resources.MessageBasedResource:
        """Return the port object if it is a pyvisa resource that supports message-based I/O."""
        if not isinstance(self.port, pyvisa.resources.MessageBasedResource):
            msg = (
                f"Raw I/O is not supported for port {self.port_properties['ID']}, because its port object "
                f"{type(self.port).__name__} does not provide message-based VISA I/O."
            )
            raise NotImplementedError(msg)
        return self.port


class GPIBport(VISAport):
    port: pyvisa.resources.GPIBInstrument | pyvisa.resources.MessageBasedResource | PrologixGPIBcontroller

    def __init__(self, ID) -> None:
        super().__init__(ID)

    def open_internal(self) -> None:
        # differentiate between visa GPIB and prologix_controller
        port_id = self.port_properties["ID"]
        if not isinstance(port_id, str):
            error(f"Cannot open GPIB port with ID {port_id} as it is not a string.")
            return

        if "Prologix" in port_id:
            # we take the last part of the ID and cutoff 'Prologix@' to get the COM port
            com_port = port_id.split("::")[-1][9:]

            # the prologix controller behaves like a port object
            # and has all function like open, close, clear, write, read
            self.port = prologix_controller[com_port]

            # we give the prologix GPIB port the chance to setup
            self.port.open(self.port_properties)

        else:
            _rm = get_resourcemanager()
            if _rm is None:
                msg = "Cannot open GPIB port as resource manager could not be opened."
                raise RuntimeError(msg)

            resource = _rm.open_resource(port_id)
            if isinstance(resource, PrologixGPIBcontroller):
                msg = "Prologix port resource found within non-prologix port object."
                raise TypeError(msg)
            if not isinstance(resource, pyvisa.resources.MessageBasedResource):
                msg = "GPIB port resource is not a MessageBasedResource."
                raise TypeError(msg)

            self.port = resource
            self.port.timeout = float(self.port_properties["timeout"]) * 1000  # must be in ms now

            if self.port_properties["GPIB_EOLwrite"] is not None:
                self.port.write_termination = self.port_properties["GPIB_EOLwrite"]

            if self.port_properties["GPIB_EOLread"] is not None:
                self.port.read_termination = self.port_properties["GPIB_EOLread"]

    def close_internal(self) -> None:
        self.port.close()

    def clear_internal(self) -> None:
        """Clear the port."""
        self.port.clear()

    def get_identification(self) -> str:
        self.write("*IDN?")
        return self.read()

    def write_internal(self, cmd) -> None:
        while time.perf_counter() - self.actualwritetime < self.port_properties["delay"]:
            time.sleep(0.01)

        if "Prologix" in self.port_properties["ID"]:
            self.port.write(cmd, self.port_properties["ID"].split("::")[1])

        else:
            self.port.write(cmd)

        self.actualwritetime = time.perf_counter()

    def write_raw_internal(self, cmd: bytes) -> None:
        """Send the bytes unchanged, keeping the write delay of write_internal().

        A Prologix controller does not support raw I/O and raises a NotImplementedError.
        """
        while time.perf_counter() - self.actualwritetime < self.port_properties["delay"]:
            time.sleep(0.01)

        super().write_raw_internal(cmd)

        self.actualwritetime = time.perf_counter()

    def read_internal(self, digits=0):
        if "Prologix" in self.port_properties["ID"]:
            answer = self.port.read(self.port_properties["ID"].split("::")[1])
        else:
            if isinstance(self.port, PrologixGPIBcontroller):
                msg = "Prologix port resource found within non-prologix port object."
                raise TypeError(
                    msg,
                )
            answer = self.port.read()

        return answer


class PXIport(VISAport):
    port: pyvisa.resources.PXIInstrument | pyvisa.resources.Resource

    def __init__(self, ID) -> None:
        super().__init__(ID)

    def open_internal(self) -> None:
        _rm = get_resourcemanager()
        if _rm is None:
            return

        self.port = _rm.open_resource(self.port_properties["ID"])
        self.port.timeout = self.port_properties["timeout"] * 1000  # must be in ms now

    def close_internal(self) -> None:
        self.port.close()

    def clear_internal(self) -> None:
        """Clear the port."""
        self.port.clear()

    def get_identification(self) -> str:
        self.write("*IDN?")
        return self.read()

    def write_internal(self, cmd) -> None:
        while time.perf_counter() - self.actualwritetime < self.port_properties["delay"]:
            time.sleep(0.01)

        self.actualwritetime = time.perf_counter()
        msg = "Writing to PXIInstruments has not been implemented yet and needs to be handled by the driver itself."
        raise NotImplementedError(msg)

    def read_internal(self, digits=0):
        msg = "Reading from PXIInstruments has not been implemented yet and needs to be handled by the driver itself."
        raise NotImplementedError(msg)


class ASRLport(VISAport):
    port: pyvisa.resources.SerialInstrument

    def __init__(self, ID) -> None:
        super().__init__(ID)

        from pyvisa.constants import Parity, StopBits

        self.parities = {
            "N": Parity.none,
            "O": Parity.odd,
            "E": Parity.even,
            "M": Parity.mark,
            "S": Parity.space,
        }

        self.stopbits = {
            1: StopBits.one,
            1.5: StopBits.one_and_a_half,
            2: StopBits.two,
        }

    # def initialize_port_properties_internal(self):

    # self.port_properties.update({
    #                             "baudrate"     : 9600,
    #                             "bytesize"     : 8,
    #                             "stopbits"     : 1,
    #                             "parity"       : "N",
    #                             "flow_control" : 2,
    #                             })

    def open_internal(self) -> None:
        _rm = get_resourcemanager()
        if _rm is None:
            return

        port = _rm.open_resource(self.port_properties["ID"])
        if not isinstance(port, pyvisa.resources.SerialInstrument):
            msg = "ASRL port resource is not a SerialInstrument."
            raise TypeError(msg)

        self.port = port

        self.port.timeout = int(self.port_properties["timeout"]) * 1000  # must be in ms now
        self.port.baud_rate = int(self.port_properties["baudrate"])
        self.port.data_bits = int(self.port_properties["bytesize"])
        self.port.stop_bits = self.stopbits[float(self.port_properties["stopbits"])]
        self.port.parity = self.parities[str(self.port_properties["parity"])]
        # self.port.flow_control = self.parities[str(self.port_properties["parity"])]

    def close_internal(self) -> None:
        self.port.close()
        self.port_properties["open"] = False

    def clear_internal(self) -> None:
        """Clear the port."""
        self.port.clear()

    def write_internal(self, cmd) -> None:
        self.port.write(cmd)
        time.sleep(self.port_properties["delay"])

    def write_raw_internal(self, cmd: bytes) -> None:
        """Send the bytes unchanged and wait for the delay time like write_internal()."""
        super().write_raw_internal(cmd)
        time.sleep(self.port_properties["delay"])

    def read_internal(self, digits=0):
        return self.port.read()


class USBTMCport(VISAport):
    port: pyvisa.resources.USBInstrument

    def __init__(self, ID) -> None:
        super().__init__(ID)

    def open_internal(self) -> None:
        _rm = get_resourcemanager()
        if _rm is None:
            return

        port = _rm.open_resource(self.port_properties["ID"])
        if not isinstance(port, pyvisa.resources.USBInstrument):
            msg = "USBTMC port resource is not a USBInstrument."
            raise TypeError(msg)
        self.port = port
        self.port.timeout = self.port_properties["timeout"] * 1000  # must be in ms now

    def close_internal(self) -> None:
        self.port.close()

    def clear_internal(self) -> None:
        """Clear the port."""
        self.port.clear()

    def get_identification(self):
        self.write("*IDN?")
        return self.read()

    def write_internal(self, cmd) -> None:
        self.port.write(cmd)

    def read_internal(self, digits=0):
        return self.port.read()


class TCPIPport(VISAport):
    port: pyvisa.resources.TCPIPInstrument | pyvisa.resources.TCPIPSocket

    def __init__(self, ID: str) -> None:
        """Initialize the TCPIP port."""
        super().__init__(ID)

    def open_internal(self) -> None:
        """Use the resource manager to open the TCPIP port and set the timeout and EOL characters."""
        _rm = get_resourcemanager()
        if _rm is None:
            return

        tcpip_address = self.get_ip_address()
        port = _rm.open_resource(tcpip_address)
        if not isinstance(port, (pyvisa.resources.TCPIPInstrument, pyvisa.resources.TCPIPSocket)):
            msg = f"TCPIP port resource {tcpip_address} is not a TCPIPInstrument or TCPIPSocket."
            raise TypeError(msg)

        self.port = port
        self.port.timeout = self.port_properties["timeout"] * 1000  # must be in ms now

        if self.port_properties["TCPIP_EOLwrite"] is not None:
            self.port.write_termination = self.port_properties["TCPIP_EOLwrite"]

        if self.port_properties["TCPIP_EOLread"] is not None:
            self.port.read_termination = self.port_properties["TCPIP_EOLread"]

    def get_ip_address(self) -> str:
        """Returns the IP address of the TCPIP port, including the port number if specified."""
        ip_address = str(self.port_properties["ID"])

        # if the ip address does not already contain a port number, add the fixed port number
        if ip_address.count(":") == 0 and self.port_properties["fixed_port"]:
            ip_address += f":{self.port_properties['fixed_port']}"

        return ip_address

    def close_internal(self) -> None:
        """Close the TCPIP port."""
        self.port.close()

    def clear_internal(self) -> None:
        """Clear the port."""
        self.port.clear()

    def get_identification(self) -> str:
        """Returns the *IDN of the TCPIP port."""
        self.write("*IDN?")
        return self.read()

    def write_internal(self, cmd: str) -> None:
        """Write the command to the port and wait for the delay time."""
        self.port.write(cmd)
        time.sleep(self.port_properties["delay"])

    def write_raw_internal(self, cmd: bytes) -> None:
        """Send the bytes unchanged and wait for the delay time like write_internal()."""
        super().write_raw_internal(cmd)
        time.sleep(self.port_properties["delay"])

    def debug(self, msg: str) -> None:
        """Print debug information for the port."""
        debug(f"{self.get_ip_address()} {msg}")

    def read_internal(self, digits=0):
        return self.port.read()


class SOCKETport(Port):
    """Port class for sockets."""

    port: socket.socket

    def __init__(self, ID: str) -> None:
        """Initialize the socket port."""
        super().__init__(ID)

        self.buffer: bytes = b""
        """A buffer to store the incoming data."""

        self.write_termination: str = ""
        self.read_termination: str = ""
        self.last_write_time: float = 0.0
        """The last time a write command was executed."""

    def open_internal(self) -> None:
        """Open the socket."""
        self.clear_buffer()

        self.port = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.port.settimeout(0.1)
        host, port = self.get_host_port()
        self.port.connect((host, port))

        if self.port_properties["SOCKET_EOLwrite"] is not None:
            self.write_termination = self.port_properties["SOCKET_EOLwrite"]
        else:
            self.write_termination = ""

        if self.port_properties["SOCKET_EOLread"] is not None:
            self.read_termination = self.port_properties["SOCKET_EOLread"]
        else:
            self.read_termination = ""

        self.last_write_time = time.time()

    def get_host_port(self) -> tuple[str, int]:
        """Extract the host and port of the port string. Use the fixed port if specified."""
        port_id = self.port_properties["ID"]

        port: str | int = ""
        ok, host, port = is_IP(port_id)
        if not ok:
            # this can happen if HOST is no IPv4 address but a domain or localhost
            host, port = port_id.split(":")

        # Use the fixed port only if no other port is specified in the port_id
        if not port and self.port_properties["fixed_port"]:
            port = self.port_properties["fixed_port"]

        return host, int(port)

    def close_internal(self) -> None:
        """Closing the socket."""
        self.port.close()

    def get_identification(self) -> str:
        """Returns the *IDN of the socket."""
        self.write("*IDN?")
        return self.read()

    def clear_internal(self) -> None:
        """Read out the buffer until its empty."""
        # Set a 1ms timeout for maximum read out speed
        # Use >0 to avoid non-blocking mode (which might not read out all data)
        timeout = self.port.gettimeout()
        try:
            self.port.settimeout(0.001)
            with contextlib.suppress(socket.timeout):
                while True:
                    data = self.read_chunk(4096)
                    if not data:
                        break
        finally:
            # Set the timeout back to the original value
            self.port.settimeout(timeout)
        self.clear_buffer()

    def write_internal(self, cmd: str) -> None:
        """Write the command to the port and wait for the delay time."""
        if time.time() - self.last_write_time < self.port_properties["delay"]:
            time.sleep(
                self.port_properties["delay"] - (time.time() - self.last_write_time),
            )

        encoding = self.port_properties["encoding"]
        self.port.sendall((cmd + self.write_termination).encode(encoding))

        self.last_write_time = time.time()

    def write_raw_internal(self, cmd: bytes) -> None:
        """Send the bytes unchanged, without write termination, and wait for the delay time like write_internal()."""
        if time.time() - self.last_write_time < self.port_properties["delay"]:
            time.sleep(
                self.port_properties["delay"] - (time.time() - self.last_write_time),
            )

        self.port.sendall(cmd)

        self.last_write_time = time.time()

    def read_internal(self, digits: int = 0) -> str:
        """Read until EOL character is found or a given number of digits is reached.

        Returns the minimum of the two.
        Digits can only be used for single byte encodings.
        """
        encoding = self.port_properties["encoding"]
        return self.read_until(digits, self.get_read_termination()).decode(encoding)

    def read_raw_internal(self) -> bytes:
        """Read one message up to and including the read termination, as in read_internal().

        Without read termination, a stream socket has no message boundary, so this raises a TimeoutError.
        """
        return self.read_until(0, self.get_read_termination())

    def read_bytes_internal(self, count: int, *, break_on_termchar: bool) -> bytes:
        """Read count bytes, stopping after the read termination only with break_on_termchar.

        At a timeout, the bytes received so far are removed from the buffer and passed to the IncompleteMessageError.
        """
        eol = self.get_read_termination() if break_on_termchar else b""
        try:
            return self.read_until(count, eol)
        except TimeoutError:
            received = self.buffer
            self.clear_buffer()
            port_id = self.port_properties["ID"]
            raise IncompleteMessageError(port_id, received, count, break_on_termchar=break_on_termchar) from None

    def get_read_termination(self) -> bytes:
        """Return the encoded read termination, or no bytes if it is not set."""
        if not self.read_termination:
            return b""
        return self.read_termination.encode(self.port_properties["encoding"])

    def read_until(self, digits: int, eol: bytes) -> bytes:
        """Return the bytes up to the given number of digits or up to and including eol, whichever comes first.

        The bytes are taken from the buffer, which is filled from the socket until the timeout of the port.
        """
        start_t = time.time()

        while True:
            # If both EOL and digits are given, return the minimum of both
            # Start with a digit_index larger than the available buffer size to trigger the readout if it is not updated
            digit_index = len(self.buffer) + 1
            if 0 < digits <= len(self.buffer):
                digit_index = digits

            # Start with an EOL index larger than the available buffer size to trigger the readout if it is not updated
            eol_index = float("inf")
            if eol and eol in self.buffer:
                eol_index = self.buffer.find(eol) + len(eol)

            answer_index = min(digit_index, eol_index)
            if 0 < answer_index <= len(self.buffer):
                answer = self.buffer[: int(answer_index)]
                self.buffer = self.buffer[int(answer_index) :]
                return answer

            if time.time() - start_t > float(self.port_properties["timeout"]):
                msg = "No EOL found or sufficient digits received from socket."
                raise TimeoutError(msg)

            # Otherwise, read more data
            missing_bytes = digits - len(self.buffer) if digits > 0 else 1024
            with contextlib.suppress(socket.timeout):
                self.buffer += self.read_chunk(missing_bytes)

    def read_chunk(self, digits: int = 1024) -> bytes:
        """Read a chunk of data from the socket."""
        return self.port.recv(digits)

    def clear_buffer(self) -> None:
        """Clear the buffer."""
        self.buffer = b""


class COMport(Port):
    port: serial.Serial

    def __init__(self, ID) -> None:
        super().__init__(ID)

        self.port = serial.Serial()

    # def initialize_port_properties_internal(self):

    # self.port_properties.update({
    #                             "baudrate": 9600,
    #                             "bytesize": 8,
    #                             "parity": 'N',
    #                             "stopbits": 1,
    #                             "xonxoff": False,
    #                             "rtscts": False,
    #                             "dsrdtr": False,
    #                             "rts": True,
    #                             "dtr": True,
    #                             "raw_write": False,
    #                             "raw_read": False,
    #                             "encoding": "latin-1",
    #                             })

    def refresh_port(self) -> None:
        """Apply the port properties to the pyserial port, including the write timeout of get_write_timeout()."""
        self.port.port = str(self.port_properties["ID"])
        self.port.timeout = float(self.port_properties["timeout"])
        self.port.write_timeout = self.get_write_timeout()
        self.port.baudrate = int(self.port_properties["baudrate"])
        self.port.bytesize = int(self.port_properties["bytesize"])
        self.port.parity = str(self.port_properties["parity"])
        self.port.stopbits = self.port_properties["stopbits"]
        self.port.xonxoff = bool(self.port_properties["xonxoff"])
        self.port.rtscts = bool(self.port_properties["rtscts"])
        self.port.dsrdtr = bool(self.port_properties["dsrdtr"])
        self.port.rts = bool(self.port_properties["rts"])
        self.port.dtr = bool(self.port_properties["dtr"])

    def get_write_timeout(self) -> float:
        """Return the time in s that the port may take to accept a write: the read timeout, but at least 5 s.

        Large blocks get more time, see write_serial(). A device that holds back data with flow control while it is
        busy usually has a long read timeout as well.
        """
        return max(float(self.port_properties["timeout"]), SERIAL_MIN_WRITE_TIMEOUT)

    def open_internal(self) -> None:
        self.refresh_port()

        if not self.port.is_open:
            self.port.open()
        else:
            self.port.close()
            self.port.open()

    def close_internal(self) -> None:
        self.port.close()
        self.port_properties["open"] = False

    def clear_internal(self) -> None:
        """Clear the port."""
        self.port.reset_input_buffer()
        self.port.reset_output_buffer()

    def write_internal(self, cmd: str | bytes | bytearray) -> None:
        """Encode cmd and send it with the EOL, after the write delay.

        Bytes are sent as they are, and the encoded EOL is appended. With 'raw_write', cmd must be bytes.
        """
        while time.perf_counter() - self.actualwritetime < self.port_properties["delay"]:
            time.sleep(0.01)

        if self.port_properties["EOLwrite"] is not None:
            eol = self.port_properties["EOLwrite"]
        else:
            eol = self.port_properties["EOL"]

        encoding = self.port_properties["encoding"]
        if isinstance(cmd, (bytes, bytearray)):
            # with raw_write, cmd is sent as is, but the encoded eol/terminator is still appended
            cmd_bytes = bytes(cmd) + eol.encode(encoding)
        elif self.port_properties["raw_write"]:
            msg = f"With the port property 'raw_write', write() needs bytes, not {type(cmd).__name__}."
            raise TypeError(msg)
        else:
            cmd_bytes = (cmd + eol).encode(encoding)

        write_serial(self.port, cmd_bytes, self.port_properties["type"], self.port_properties["ID"])

        self.actualwritetime = time.perf_counter()

    def read_internal(self, digits=0):
        if digits == 0:
            answer, EOLfound = self.readline()

            if not self.port_properties["raw_read"]:
                try:
                    answer = answer.decode(self.port_properties["encoding"])
                except:
                    error(
                        "Unable to decode the reading from {}. Please check whether the baudrate "
                        "and the terminator are correct (Ports -> PortManager -> COM). "
                        "You can get the raw reading by setting the key 'raw_read' of "
                        "self.port_properties to True".format(self.port_properties["ID"]),
                    )
                    raise

        else:
            answer = self.port.read(digits)
            if len(answer) < digits and self.port_properties["Exception"] is True:
                raise IncompleteMessageError(self.port_properties["ID"], answer, digits)

            EOLfound = True

            if not self.port_properties["raw_read"]:
                try:
                    answer = answer.decode(self.port_properties["encoding"])
                except:
                    error(
                        "Unable to decode the reading from {}. Please check whether the baudrate "
                        "and the terminator are correct (Ports -> PortManager -> COM). "
                        "You can get the raw reading by setting the key 'raw_read' of "
                        "self.port_properties to True".format(self.port_properties["ID"]),
                    )
                    raise

        if answer == "" and not EOLfound and self.port_properties["Exception"] is True:
            msg = (
                "Port '{}' with ID '{}' does not respond.\n"
                "Check port properties, e.g. timeout, EOL,.. via Port -> PortManager -> COM".format(
                    self.port_properties["type"],
                    self.port_properties["ID"],
                )
            )
            raise Exception(
                msg,
            )

        return answer

    def check_read_length(self, digits: int, received: str | bytes, answer: str | bytes) -> None:
        """Raise a MessageLengthError if decoding or stripping changed the length of a read with digits > 0.

        Short reads already raise an IncompleteMessageError in read_internal(). Nothing is raised if the port property
        'Exception' is False.
        """
        if digits > 0 and len(answer) != digits and self.port_properties["Exception"] is True:
            raise MessageLengthError(self.port_properties["ID"], received, answer, digits)

    def write_raw_internal(self, cmd: bytes) -> None:
        """Send the bytes unchanged, keeping the write delay of write_internal().

        Unlike write_internal() with 'raw_write', no EOL is appended.
        """
        while time.perf_counter() - self.actualwritetime < self.port_properties["delay"]:
            time.sleep(0.01)

        write_serial(self.port, cmd, self.port_properties["type"], self.port_properties["ID"])

        self.actualwritetime = time.perf_counter()

    def read_raw_internal(self) -> bytes:
        """Read one message up to and including the EOL.

        Unlike read_internal(), a TimeoutError is raised if the EOL does not arrive in time.
        """
        answer, eol_found = self.read_until_eol(self.get_eol_read())
        if not eol_found:
            msg = f"Port {self.port_properties['ID']} received no EOL within the timeout: {answer!r}"
            raise TimeoutError(msg)
        return answer

    def read_bytes_internal(self, count: int, *, break_on_termchar: bool) -> bytes:
        """Read count bytes, stopping after the EOL only with break_on_termchar.

        Unlike read_internal() with digits, an IncompleteMessageError is raised if the bytes do not arrive in time.
        """
        if break_on_termchar:
            answer, eol_found = self.read_until_eol(self.get_eol_read(), max_count=count)
            complete = eol_found or len(answer) == count
        else:
            answer = self.port.read(count)
            complete = len(answer) == count

        if not complete:
            port_id = self.port_properties["ID"]
            raise IncompleteMessageError(port_id, answer, count, break_on_termchar=break_on_termchar)
        return answer

    def in_waiting(self):
        return self.port.in_waiting

    def readline(self):
        # this function allows to change the EOL, rewritten from pyserial
        eol = self.get_eol_read()
        line, eol_found = self.read_until_eol(eol)
        return line[: -len(eol)], eol_found

    def get_eol_read(self) -> bytes:
        """Return the encoded EOL for reading, which is 'EOLread' or, if it is not set, 'EOL'."""
        eol = self.port_properties["EOLread"]
        if eol is None:
            eol = self.port_properties["EOL"]
        return eol.encode(self.port_properties["encoding"])

    def read_until_eol(self, eol: bytes, max_count: int = 0) -> tuple[bytes, bool]:
        """Read byte by byte until eol, the timeout, or max_count bytes if it is greater than 0.

        Returns:
            The bytes received, including eol, and whether eol was received.
        """
        line = bytearray()

        eol_found = False

        while True:
            c = self.port.read(1)
            if c:
                line += c
                if line[-len(eol) :] == eol:
                    eol_found = True
                    break
                if len(line) == max_count:
                    break

            else:
                break

        return bytes(line), eol_found

    def get_identification(self) -> str:
        """Get details of the COM port.

        In contrast to the other get_identification functions which return instrument identifications, this
        function returns details about the COM Port (or USB-COM adapter if one is used) itself.
        Therefore this should be considered an unstable feature that might be changed in the future.

        Returns:
            The hwid of the COM port.
        """
        ports = serial.tools.list_ports.comports()

        port_info = "No info available"
        for port in ports:
            if port.device == self.port_ID:
                debug(
                    "Identification for COM ports is an experimental feature and will probably change in the future.",
                )
                port_info = port.hwid
                break

        return port_info


class PrologixGPIBcontroller:
    def __init__(self, address: str) -> None:
        """Prepare the serial port of the Prologix controller at address, e.g. a COM port, without opening it."""
        # basically the address could be used for COM ports but also for Ethernet
        # at the moment, only COM is supported, but Ethernet could be added later
        self._address: str = ""
        self.set_address(address)

        self._current_gpib_ID: str | None = None

        self.ID_port_properties: dict[str, PortProperties] = {}

        self.port = serial.Serial()
        self.port.port = self.get_address()
        self.port.baudrate = 115200  # fixed, Prologix adapter automatically recognize the baudrate (tested with v6.0)
        self.port.write_timeout = SERIAL_MIN_WRITE_TIMEOUT

        self.terminator_character = {
            "\r\n": 0,
            "\r": 1,
            "\n": 2,
            "": 3,
        }

    def set_address(self, address) -> None:
        self._address = str(address)

    def get_address(self) -> str:
        return self._address

    def list_resources(self) -> list[str]:
        if self._address:
            return ["GPIB::%i::Prologix@%s" % (i, self._address) for i in range(1, 31, 1)]
        return []

    def open(self, port_properties) -> None:
        ID = port_properties["ID"].split("::")[1]

        self.ID_port_properties[ID] = port_properties

        if not self.port.is_open:
            self.port.open()

        self.port.timeout = self.ID_port_properties[ID]["timeout"]
        self.port.timeout = 0.1

        self.port.reset_input_buffer()
        self.port.reset_output_buffer()

        self.set_controller_in_charge()  # Controller in Charge CIC

        self.set_mode(1)  # 1 = controller mode

        terminator = "\r\n"

        gpib_eol_write = self.ID_port_properties[ID]["GPIB_EOLwrite"]
        if gpib_eol_write is not None:
            terminator = gpib_eol_write

        gpib_eol_read = self.ID_port_properties[ID]["GPIB_EOLread"]
        if gpib_eol_read is not None:
            terminator = gpib_eol_read

        if terminator in self.terminator_character:
            terminator_index = self.terminator_character[terminator]
        else:
            debug(
                f"Terminator '{terminator!r}' cannot be set for Prologix adapter at {ID!s}. Fallback to CR/LF.",
            )
            terminator_index = 0  # CR/LF

        self.set_eos(terminator_index)  # see self.terminator_character for all options

        self.set_eoi(1)  # 1 = eoi at end

        self.set_auto(0)  # 0 =  no read-after-write

        self.set_read_timeout(0.05)  # read timeout in s
        # self.set_readtimeout(self.ID_port_properties[ID]["timeout"])  # read timeout in s

        # print("mode to listenonly set")

    def clear(self) -> None:
        if self.port.is_open:
            self.port.reset_input_buffer()
            self.port.reset_output_buffer()

    def close(self) -> None:
        if self.port.is_open:
            self.port.close()

    def write(self, cmd: str = "", ID: str = "") -> None:
        """Send a non-empty command string to the Prologix controller, changing the GPIB address before if needed.

        A WriteTimeoutError is raised if the controller does not accept the command in time.
        """
        if cmd != "":
            if ID == "" or cmd.startswith("++"):
                msg = (cmd + "\n").encode("latin-1")

            else:
                if self._current_gpib_ID != ID:
                    # the address of the controller is unknown until '++addr' has been written
                    self._current_gpib_ID = None

                    # set to current GPIB address
                    # calls 'write' again, but as the command starts with '++' will not lead to an endless iteration
                    self.write(f"++addr {ID}")
                    self._current_gpib_ID = str(ID)

                # some special characters need to be escaped before sending
                # we start to replace ESC as it will be added by other commands as well
                # and would be otherwise replaced again
                cmd.replace(chr(27), chr(27) + chr(27))  # ESC (ASCII 27)
                cmd.replace(chr(13), chr(27) + chr(13))  # CR  (ASCII 13)
                cmd.replace(chr(10), chr(27) + chr(10))  # LF  (ASCII 10)
                cmd.replace(chr(43), chr(27) + chr(43))  # ‘+’ (ASCII 43)

                msg = (cmd + "\n").encode(self.ID_port_properties[ID]["encoding"])

            # print("write:", msg)
            write_serial(self.port, msg, "Prologix", self._address)

    def read(self, ID):
        """Requests an answer from the instruments and returns it."""
        # needed to make sure that there is a short delay since the last write
        # time.sleep(self.ID_port_properties[ID]["delay"])

        # print("in waiting:", self.port.in_waiting)

        starttime = time.perf_counter()

        msg = b""

        while time.perf_counter() - starttime < self.ID_port_properties[ID]["timeout"]:
            self.write("++read eoi")  # requesting an answer

            msg += self.port.readline()
            # print("Prologix read message:", msg)

            if b"\n" in msg:
                break

        if self.ID_port_properties[ID]["rstrip"]:
            msg = msg.rstrip()

        return msg.decode(self.ID_port_properties[ID]["encoding"])

    def set_controller_in_charge(self) -> None:
        self.write("++ifc")

    def set_mode(self, mode) -> None:
        self.write(f"++mode {mode!s}")

    def get_mode(self):
        self.write("++mode")
        return self.port.readline().rstrip().decode()

    def set_eos(self, eos) -> None:
        self.write(
            f"++eos {eos!s}",
        )  # EOS terminator - 0:CR+LF, 1:CR, 2:LF, 3:None

    def get_eos(self):
        self.write("++eos")
        return self.port.readline().rstrip().decode()

    def set_eoi(self, eoi) -> None:
        self.write(f"++eoi {eoi!s}")  # 0 = no eoi at end, 1 = eoi at end

    def get_eoi(self):
        self.write("++eoi")
        return self.port.readline().rstrip().decode()

    def set_auto(self, auto) -> None:
        self.write(
            f"++auto {auto!s}",
        )  # 0 not read-after-write, 1 = read-after-write

    def get_auto(self):
        self.write("++auto")
        return self.port.readline().rstrip().decode()

    def set_read_timeout(self, readtimeout) -> None:
        """Set the read timeout in s."""
        # conversion from s to ms, maximum is 3000, minimum is 1
        self.write(
            "++read_tmo_ms %i" % int(max(1, min(3000, float(readtimeout) * 1000))),
        )

    def get_readtimeout(self) -> float:
        self.write("++read_tmo_ms")
        return float(self.port.readline().rstrip().decode()) / 1000.0  # conversion from ms to s

    def set_listenonly(self, listenonly) -> None:
        """Set listen-only, only supported in mode = device!"""
        self.write(
            f"++lon {listenonly!s}",
        )  # 0 disable 'listen-only' mode, 1 enable 'listen-only' mode

    def get_listenonly(self):
        self.write("++lon")
        return self.port.readline().rstrip().decode()

    def get_version(self):
        self.write("++ver")
        return self.port.readline().rstrip().decode()


def add_prologix_controller(address) -> None:
    controller = PrologixGPIBcontroller(address)
    prologix_controller[address] = controller


def remove_prologix_controller(address: str) -> None:
    prologix_controller.pop(address, None)


def get_prologix_controllers() -> list[PrologixGPIBcontroller]:
    return list(prologix_controller.values())


prologix_controller: dict[str, PrologixGPIBcontroller] = {}
# add_prologix_controller("COM23")

rm = open_resourcemanager()

port_types: dict[str, PortType] = {
    "COM": COM(),
    # "MODBUS": MODBUS(),
    "GPIB": GPIB(),
    "PXI": PXI(),
    # "ASRL": ASRL(), # Serial communication via visa runtime, just used for testing at the moment
    "USBTMC": USBTMC(),
    "TCPIP": TCPIP(),
    "SOCKET": SOCKET(),
    # "VB": VirtualBench(), # no longer supported as finding ports can be done in Device Class / Driver
}
