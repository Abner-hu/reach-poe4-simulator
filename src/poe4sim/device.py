"""Command interpreter and electrical model of the Reach RT-PoE4N tester.

The command set, response formats and error messages follow the "Reach PoE4N
Tester Manual 1.3" (section 6 and appendix A).  Everything the manual does not
specify is documented in README.md ("Assumptions").
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, fields
from typing import Callable, Optional

VERSION_STRING = (
    "Reach PoE Tester Model RT-PoE4N/24 PN 53-0003-11 Rev A 01 SW 1.02 "
    "06/26/2014 Copyright (C) 2005-2014 by Reach Technology Inc."
)
DEFAULT_HOSTNAME = "RT-PoE4"
NUM_PORTS = 24
NUM_GROUPS = 3
PORTS_PER_GROUP = NUM_PORTS // NUM_GROUPS
SUPPORTED_BAUDS = (9600, 19200, 38400, 57600, 115200)
DEFAULT_BAUD = 9600
MAX_HOSTNAME_LEN = 31
MIN_LOAD_MA = 10
GATED_LOAD_MA = 100

LF = "\n"
CRLF = "\r\n"
LFCR = "\n\r"

ERR_SYNTAX = "!Syntax error"
ERR_VERSION = "!Reach PoE Tester line card firmware versions are inconsistent"
ERR_PORT = "! invalid port value"
ERR_GROUP = "! invalid group value"
ERR_CAL_FIRST = "! run calibration first"
ERR_CLASS = "! invalid class value"
ERR_BAUD = "! unsupported baud rate"
ERR_ARGS = "! invalid arguments"

# Simulated PSE trip current (mA) by requested class.  Chosen so that the
# overload test sequences of manual appendix B behave as documented:
# class 3: 350mA ok / 390mA overload, class 4: 600 ok / 660 overload.
CLASS_TRIP_MA = {0: 375, 1: 100, 2: 175, 3: 375, 4: 630}

_PORT_KEYS = (
    "present",
    "voltage",
    "alt_voltage",
    "alt_capable",
    "negative_polarity",
    "trip_scale",
    "cal_fail",
    "over_temp",
)


@dataclass(frozen=True)
class Out:
    """One line of device output.

    `eol` is the terminator the manual's printf string uses; the session may
    normalise it.  `error` lines (those starting with "!") set the error flag.
    """

    text: str
    eol: str = CRLF
    delay: float = 0.0
    error: bool = False


def _err(text: str) -> Out:
    return Out(text, CRLF, error=True)


@dataclass
class PortProfile:
    """What is on the other end of the cable (the simulated PSE) and port faults."""

    present: bool = True
    voltage: float = 50.5
    alt_voltage: float = 50.5
    alt_capable: bool = False
    negative_polarity: bool = False
    trip_scale: float = 1.0
    cal_fail: bool = False
    over_temp: bool = False

    @classmethod
    def from_dict(cls, data: dict, base: Optional["PortProfile"] = None) -> "PortProfile":
        unknown = set(data) - set(_PORT_KEYS)
        if unknown:
            raise ValueError("unknown port option(s): " + ", ".join(sorted(unknown)))
        values = {f.name: getattr(base, f.name) for f in fields(cls)} if base else {}
        values.update(data)
        return cls(**values)


@dataclass
class DeviceConfig:
    calibration_time: float = 0.0
    ambient_c: float = 25.0
    optional_commands: bool = False
    line_card_mismatch: bool = False
    set_limit_single_pair: int = 880
    set_limit_dual_pair: int = 1400
    state_file: Optional[str] = None
    pse_defaults: dict = field(default_factory=dict)
    ports: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "DeviceConfig":
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise ValueError("unknown config key(s): " + ", ".join(sorted(unknown)))
        cfg = cls(**data)
        cfg.ports = {int(k): v for k, v in cfg.ports.items()}
        for n in cfg.ports:
            if not 1 <= n <= NUM_PORTS:
                raise ValueError(f"config port {n} out of range 1..{NUM_PORTS}")
        return cfg

    @classmethod
    def from_file(cls, path: str) -> "DeviceConfig":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))


@dataclass
class Port:
    number: int
    profile: PortProfile
    connect: tuple = (0, 0)
    connect_label: str = "0"
    detect: str = "hi"
    cap: int = 0
    cls: int = 0
    ext: int = 0
    upoe_req: tuple = (1, 0)
    upoe_label: str = "0"
    load_ma: int = MIN_LOAD_MA
    mps: Optional[tuple] = None
    shorted: int = 0
    calibrated: bool = True
    tripped: bool = False

    def reset(self) -> None:
        self.connect = (0, 0)
        self.connect_label = "0"
        self.detect = "hi"
        self.cap = 0
        self.cls = 0
        self.ext = 0
        self.upoe_req = (1, 0)
        self.upoe_label = "0"
        self.load_ma = MIN_LOAD_MA
        self.mps = None
        self.shorted = 0
        self.tripped = False


@dataclass(frozen=True)
class Cmd:
    name: str
    min_len: int
    handler: str
    scope: str  # "global" or "port"
    star: bool = False  # may be typed with a leading "*"
    optional: bool = False  # "not typically available" in the manual


COMMANDS = (
    Cmd("help", 2, "cmd_help", "global"),
    Cmd("?", 1, "cmd_help", "global"),
    Cmd("version", 4, "cmd_version", "global"),
    Cmd("errors", 3, "cmd_errors", "global"),
    Cmd("hostname", 4, "cmd_hostname", "global"),
    Cmd("baudrate", 4, "cmd_baud", "global", star=True),
    Cmd("echo", 4, "cmd_echo", "global", star=True),
    Cmd("boot", 4, "cmd_boot", "global", star=True),
    Cmd("cal", 3, "cmd_cal", "port"),
    Cmd("cap", 3, "cmd_cap", "port"),
    Cmd("class", 2, "cmd_class", "port"),
    Cmd("upoe", 4, "cmd_upoe", "port"),
    Cmd("connect", 4, "cmd_connect", "port"),
    Cmd("detect", 3, "cmd_detect", "port"),
    Cmd("external", 3, "cmd_ext", "port"),
    Cmd("meas2", 5, "cmd_meas2", "port"),
    Cmd("reset", 3, "cmd_reset", "port"),
    Cmd("set", 3, "cmd_set", "port"),
    Cmd("short", 2, "cmd_short", "port", optional=True),
    Cmd("status", 2, "cmd_status", "port"),
    Cmd("temp", 4, "cmd_temp", "port"),
)

HELP_LINES = (
    "Reach PoE Tester commands (abbreviations in []). Commands end with <CR>.",
    "  he[lp] | ?                 this list",
    "  vers[ion]                  software and hardware version",
    "  err[ors]                   report and clear the error flag",
    "  host[name] NAME            change the prompt (max 31 characters)",
    "  baud RATE                  9600 19200 38400 57600 115200; use *boot to apply",
    "  echo TEXT                  echo TEXT back",
    "  *boot                      reset to the power-on state",
    "Port commands take an optional prefix pN (N=1..24) or gM (M=1..3):",
    "  cal                        run load calibration",
    "  cap [on|off]               10uF capacitor across the bridge",
    "  cl[ass] [0-4]              IEEE load class",
    "  upoe [on|off|m,a]          UPoE mode / required power-good pairs",
    "  conn[ect] [on|off|m,a]     connect load to the port (main,alt pair)",
    "  det[ect] [ok|hi]           IEEE signature resistance (24.9K / 36K)",
    "  ext[ernal] [on|off]        data path to the neighbouring port",
    "  meas2                      main and alt pair voltage",
    "  res[et]                    fully disconnect",
    "  set MA                     load current in mA",
    "  st[atus]                   power-good status of the PD controllers",
    "  temp                       heatsink temperature",
)

_PREFIX_RE = re.compile(r"^[pPgG]\d*$")
_UINT_RE = re.compile(r"^\d+$")
_PAIR_RE = re.compile(r"^([01]),([01])$")


def _split_word(text: str) -> tuple:
    m = re.match(r"(\S+)\s*(.*)", text, re.S)
    return m.group(1), m.group(2).strip()


def _parse_onoff(token: str) -> Optional[int]:
    t = token.lower()
    if t in ("on", "1"):
        return 1
    if t in ("off", "0"):
        return 0
    return None


class Device:
    """A single RT-PoE4N unit.  Feed it command lines with `execute`."""

    def __init__(self, config: Optional[DeviceConfig] = None):
        self.config = config or DeviceConfig()
        base = PortProfile.from_dict(self.config.pse_defaults)
        self.ports = [
            Port(n, PortProfile.from_dict(self.config.ports.get(n, {}), base))
            for n in range(1, NUM_PORTS + 1)
        ]
        self.hostname = DEFAULT_HOSTNAME
        self.error_flag = False
        self.pending_baud = self._load_baud()
        self.active_baud = self.pending_baud
        self._power_on()

    # -- persistence -------------------------------------------------------

    def _load_baud(self) -> int:
        path = self.config.state_file
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    baud = int(json.load(fh).get("baud", DEFAULT_BAUD))
                if baud in SUPPORTED_BAUDS:
                    return baud
            except (OSError, ValueError, AttributeError):
                pass
        return DEFAULT_BAUD

    def _save_baud(self) -> None:
        path = self.config.state_file
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"baud": self.pending_baud}, fh)
        except OSError:
            pass

    # -- public API --------------------------------------------------------

    @property
    def prompt(self) -> str:
        return self.hostname + ">"

    def power_on_banner(self) -> list:
        """Output of a power-on / *boot: version, calibration, blank line."""
        step = self.config.calibration_time / NUM_PORTS
        out = [Out(VERSION_STRING), Out("Calibrating all ports..")]
        for port in self.ports:
            out.append(self._cal_line(port, step))
        out.append(Out(""))
        return out

    def execute(self, line: str) -> list:
        """Run one command line (without terminator) and return its output."""
        out = self._dispatch(line)
        if any(o.error for o in out):
            self.error_flag = True
        return out

    # -- dispatch ----------------------------------------------------------

    def _dispatch(self, line: str) -> list:
        text = line.strip()
        if not text:
            return []
        first, rest = _split_word(text)

        ports = None
        prefix = None
        if _PREFIX_RE.match(first):
            prefix = first
            selected = self._select(prefix)
            if isinstance(selected, Out):
                return [selected]
            ports = selected
            if not rest:
                return [_err(ERR_SYNTAX)]
            first, rest = _split_word(rest)

        cmd = self._lookup(first)
        if cmd is None:
            return [_err(ERR_SYNTAX)]
        if cmd.scope == "global":
            if prefix is not None:
                return [_err(ERR_SYNTAX)]
            handler: Callable = getattr(self, cmd.handler)
            return handler(rest)
        if ports is None:
            ports = self.ports
        args = rest.split()
        handler = getattr(self, cmd.handler)
        return handler(ports, args)

    def _lookup(self, token: str) -> Optional[Cmd]:
        t = token.lower()
        star = t.startswith("*")
        if star:
            t = t[1:]
        if not t:
            return None
        for cmd in COMMANDS:
            if star and not cmd.star:
                continue
            if cmd.optional and not self.config.optional_commands:
                continue
            if len(t) >= cmd.min_len and cmd.name.startswith(t):
                return cmd
        return None

    def _select(self, prefix: str):
        kind = prefix[0].lower()
        digits = prefix[1:]
        number = int(digits) if digits else 0
        if kind == "p":
            if not 1 <= number <= NUM_PORTS:
                return _err(ERR_PORT)
            return [self.ports[number - 1]]
        if not 1 <= number <= NUM_GROUPS:
            return _err(ERR_GROUP)
        start = (number - 1) * PORTS_PER_GROUP
        return self.ports[start : start + PORTS_PER_GROUP]

    # -- electrical model --------------------------------------------------

    def _raw_pg(self, port: Port, pair: int) -> bool:
        prof = port.profile
        if not prof.present or port.shorted or prof.over_temp:
            return False
        if not port.connect[pair]:
            return False
        if port.detect != "ok" or port.cap:
            return False
        if pair == 1 and not prof.alt_capable:
            return False
        return True

    def pair_powered(self, port: Port, pair: int) -> bool:
        return self._raw_pg(port, pair) and not port.tripped

    def _refresh(self, ports) -> None:
        for port in ports:
            raw = [self._raw_pg(port, 0), self._raw_pg(port, 1)]
            if not any(raw):
                port.tripped = False
                continue
            if port.tripped:
                continue
            load = port.load_ma
            required = [i for i in (0, 1) if port.upoe_req[i]]
            if load > GATED_LOAD_MA and not all(raw[i] for i in required):
                load = GATED_LOAD_MA
            threshold = CLASS_TRIP_MA[port.cls] * port.profile.trip_scale
            if all(raw):
                threshold *= 2
            if load > threshold:
                port.tripped = True

    def _voltage(self, port: Port, pair: int) -> float:
        if not self.pair_powered(port, pair):
            return 0.0
        prof = port.profile
        volts = prof.voltage if pair == 0 else prof.alt_voltage
        return -volts if prof.negative_polarity else volts

    def heatsink_temp(self, port: Port) -> float:
        start = ((port.number - 1) // PORTS_PER_GROUP) * PORTS_PER_GROUP
        watts_ma = 0
        for p in self.ports[start : start + PORTS_PER_GROUP]:
            if self.pair_powered(p, 0) or self.pair_powered(p, 1):
                watts_ma += p.load_ma
        return self.config.ambient_c + 0.005 * watts_ma

    # -- power-on ----------------------------------------------------------

    def _cal_line(self, port: Port, delay: float) -> Out:
        if port.profile.cal_fail:
            port.calibrated = False
            return Out(f"!p{port.number} Autocal FAIL", CRLF, delay, error=True)
        port.calibrated = True
        return Out(f":p{port.number} Autocal OK", CRLF, delay)

    def _power_on(self) -> None:
        for port in self.ports:
            port.reset()
        self.hostname = DEFAULT_HOSTNAME
        self.active_baud = self.pending_baud
        self.error_flag = False
        self.power_on_banner()
        self.error_flag = any(not p.calibrated for p in self.ports)

    # -- global commands ---------------------------------------------------

    def cmd_help(self, rest: str) -> list:
        return [Out(line) for line in HELP_LINES]

    def cmd_version(self, rest: str) -> list:
        if rest:
            return [_err(ERR_ARGS)]
        if self.config.line_card_mismatch:
            return [_err(ERR_VERSION)]
        return [Out(VERSION_STRING)]

    def cmd_errors(self, rest: str) -> list:
        if rest:
            return [_err(ERR_ARGS)]
        if self.error_flag:
            self.error_flag = False
            return [Out("1 - one or more errors have occurred; error flag reset")]
        return [Out("0 - no errors have occurred")]

    def cmd_hostname(self, rest: str) -> list:
        if not rest:
            return [Out(self.hostname)]
        if len(rest) > MAX_HOSTNAME_LEN or any(c.isspace() for c in rest):
            return [_err(ERR_ARGS)]
        self.hostname = rest
        return []

    def cmd_baud(self, rest: str) -> list:
        args = rest.split()
        if len(args) != 1:
            return [_err(ERR_ARGS)]
        if not _UINT_RE.match(args[0]) or int(args[0]) not in SUPPORTED_BAUDS:
            return [_err(ERR_BAUD)]
        self.pending_baud = int(args[0])
        self._save_baud()
        return [
            Out(
                f"Console baud set to {self.pending_baud}. "
                "Cycle power or issue *boot to effect change.",
                LF,
            )
        ]

    def cmd_echo(self, rest: str) -> list:
        return [Out(rest, LF)]

    def cmd_boot(self, rest: str) -> list:
        if rest:
            return [_err(ERR_ARGS)]
        for port in self.ports:
            port.reset()
        self.hostname = DEFAULT_HOSTNAME
        self.active_baud = self.pending_baud
        self.error_flag = False
        return self.power_on_banner()

    # -- port commands -----------------------------------------------------

    def _need_cal(self, ports) -> Optional[Out]:
        if any(not p.calibrated for p in ports):
            return _err(ERR_CAL_FIRST)
        return None

    def cmd_cal(self, ports, args) -> list:
        if args:
            return [_err(ERR_ARGS)]
        step = self.config.calibration_time / NUM_PORTS
        return [self._cal_line(p, step) for p in ports]

    def _onoff_cmd(self, ports, args, attr: str, fmt: str, eol: str = CRLF) -> list:
        if len(args) > 1:
            return [_err(ERR_ARGS)]
        if args:
            value = _parse_onoff(args[0])
            if value is None:
                return [_err(ERR_ARGS)]
            for p in ports:
                setattr(p, attr, value)
            self._refresh(ports)
        return [Out(fmt.format(n=p.number, s=getattr(p, attr)), eol) for p in ports]

    def cmd_cap(self, ports, args) -> list:
        return self._onoff_cmd(ports, args, "cap", ":p{n} cap {s}", CRLF)

    def cmd_ext(self, ports, args) -> list:
        return self._onoff_cmd(ports, args, "ext", ":p{n} Ext Ref {s}", LF)

    def cmd_short(self, ports, args) -> list:
        return self._onoff_cmd(ports, args, "shorted", ":p{n} short {s}", LF)

    def cmd_class(self, ports, args) -> list:
        if len(args) > 1:
            return [_err(ERR_ARGS)]
        if args:
            if not _UINT_RE.match(args[0]) or int(args[0]) > 4:
                return [_err(ERR_CLASS)]
            err = self._need_cal(ports)
            if err:
                return [err]
            for p in ports:
                p.cls = int(args[0])
            self._refresh(ports)
        return [Out(f":p{p.number} class {p.cls}", LF) for p in ports]

    def _parse_pair(self, args):
        """Return (pair, label) for on/off/1/0/'m,a'; None if invalid."""
        joined = "".join(args)
        m = _PAIR_RE.match(joined)
        if m:
            return (int(m.group(1)), int(m.group(2))), joined
        if len(args) == 1:
            value = _parse_onoff(args[0])
            if value is not None:
                return (value, value), str(value)
        return None

    def cmd_connect(self, ports, args) -> list:
        if args:
            parsed = self._parse_pair(args)
            if parsed is None:
                return [_err(ERR_ARGS)]
            for p in ports:
                p.connect, p.connect_label = parsed
            self._refresh(ports)
        return [
            Out(f":p{p.number} Connect Sig {p.connect_label}", LF) for p in ports
        ]

    def cmd_upoe(self, ports, args) -> list:
        if args:
            parsed = self._parse_pair(args)
            if parsed is None:
                return [_err(ERR_ARGS)]
            pair, label = parsed
            if "," not in label:
                # "on" requires both pairs; regular mode requires the main pair.
                pair = (1, 1) if pair[0] else (1, 0)
            for p in ports:
                p.upoe_req, p.upoe_label = pair, label
            self._refresh(ports)
        return [Out(f":p{p.number} upoe {p.upoe_label}", LFCR) for p in ports]

    def cmd_detect(self, ports, args) -> list:
        if len(args) > 1:
            return [_err(ERR_ARGS)]
        if args:
            value = args[0].lower()
            if value not in ("ok", "hi"):
                return [_err(ERR_ARGS)]
            for p in ports:
                p.detect = value
            self._refresh(ports)
        return [Out(f":p{p.number} det {p.detect}", LF) for p in ports]

    def cmd_meas2(self, ports, args) -> list:
        if args:
            return [_err(ERR_ARGS)]
        return [
            Out(
                f":p{p.number} {self._voltage(p, 0):.1f}V, {self._voltage(p, 1):.1f}V",
                LFCR,
            )
            for p in ports
        ]

    def cmd_reset(self, ports, args) -> list:
        if args:
            return [_err(ERR_ARGS)]
        for p in ports:
            p.reset()
        return [Out(f":p{p.number} reset", LF) for p in ports]

    def _set_limit(self, port: Port) -> tuple:
        """Return (limit shown in the message, highest accepted value)."""
        if port.connect == (1, 1):
            limit = self.config.set_limit_dual_pair
            return limit, limit - 1
        limit = self.config.set_limit_single_pair
        return limit, limit

    def cmd_set(self, ports, args) -> list:
        if not args or not _UINT_RE.match(args[0]):
            return [_err(ERR_ARGS)]
        value = int(args[0])
        mps = None
        if len(args) > 1:
            if (
                not self.config.optional_commands
                or len(args) != 4
                or args[1].lower() != "mps"
                or not _UINT_RE.match(args[2])
                or not _UINT_RE.match(args[3])
                or int(args[2]) == 0
                or int(args[3]) == 0
            ):
                return [_err(ERR_ARGS)]
            mps = (int(args[2]), int(args[3]))
        err = self._need_cal(ports)
        if err:
            return [err]
        for p in ports:
            limit, highest = self._set_limit(p)
            if value > highest:
                return [_err(f"! Error: set limit is {limit}mA")]
        out = []
        for p in ports:
            at_min = value < MIN_LOAD_MA
            p.load_ma = MIN_LOAD_MA if at_min else value
            p.mps = mps
            if mps:
                out.append(
                    Out(
                        f":p{p.number} {p.load_ma}mA MPS on {mps[0]}ms, off {mps[1]}ms"
                    )
                )
            else:
                out.append(
                    Out(f":p{p.number} {p.load_ma}mA" + (" (min)" if at_min else ""))
                )
        self._refresh(ports)
        return out

    def cmd_status(self, ports, args) -> list:
        if args:
            return [_err(ERR_ARGS)]
        out = []
        for p in ports:
            out.append(
                Out(
                    f":p{p.number} PWR {int(self.pair_powered(p, 0))}, "
                    f"PWR2 {int(self.pair_powered(p, 1))}",
                    LF,
                )
            )
            if p.profile.over_temp:
                out.append(_err(f"!p{p.number} over temperature, port shut down"))
        return out

    def cmd_temp(self, ports, args) -> list:
        if args:
            return [_err(ERR_ARGS)]
        return [Out(f":p{p.number} temp {self.heatsink_temp(p):.1f}C", LF) for p in ports]
