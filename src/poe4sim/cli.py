"""Command line entry point: reach-poe4-simulator."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from typing import Optional

from . import __version__
from .device import Device, DeviceConfig
from .server import PtyEndpoint, make_session_factory, start_tcp

DEFAULT_TCP_PORT = 7001
DEFAULT_PTY_LINK = "/tmp/ttyPOE4"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="reach-poe4-simulator",
        description="Simulator of the Reach RT-PoE4N 24-port PoE tester serial console "
        "(prompt 'RT-PoE4>', commands terminated by CR).",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    g = p.add_argument_group("serial port exposure")
    g.add_argument("--bind", default="127.0.0.1", help="TCP bind address (default: %(default)s)")
    g.add_argument(
        "--port", type=int, default=DEFAULT_TCP_PORT, help="TCP port (default: %(default)s)"
    )
    g.add_argument("--no-tcp", action="store_true", help="do not open the TCP port")
    g.add_argument(
        "--pty",
        nargs="?",
        const=DEFAULT_PTY_LINK,
        metavar="LINK",
        help="also create a pseudo terminal and symlink it at LINK "
        "(default LINK: %s)" % DEFAULT_PTY_LINK,
    )
    g.add_argument(
        "--pty-mode",
        type=lambda v: int(v, 8),
        metavar="OCTAL",
        help="chmod the pty slave device, e.g. 666 so other users may open it",
    )
    g = p.add_argument_group("console behaviour")
    g.add_argument(
        "--greeting",
        choices=("none", "prompt", "banner"),
        default="none",
        help="what a newly attached console receives (default: none, like a real serial line)",
    )
    g.add_argument(
        "--lf-terminates",
        action="store_true",
        help="also accept a bare LF as command terminator (the real unit needs CR; "
        "convenient for `nc`)",
    )
    g.add_argument(
        "--raw-eol",
        action="store_true",
        help="emit the exact line endings of the manual's printf strings "
        "(\\n, \\r\\n or \\n\\r) instead of always \\r\\n",
    )
    g = p.add_argument_group("simulated unit")
    g.add_argument(
        "--calibration-time",
        type=float,
        default=0.0,
        metavar="SEC",
        help="duration of the calibration after *boot (real unit: ~10 s; default: 0)",
    )
    g.add_argument(
        "--pse-profile",
        choices=("at", "upoe"),
        default="at",
        help="simulated PSE: 'at' powers the main pair only, 'upoe' also the alt pair",
    )
    g.add_argument(
        "--enable-optional-commands",
        action="store_true",
        help="enable 'short' and 'set .. mps' (not typically available on a real unit)",
    )
    g.add_argument("--config", metavar="FILE", help="JSON file with per-port PSE/fault settings")
    g.add_argument("--state-file", metavar="FILE", help="persist the 'sticky' baud setting here")
    g.add_argument("-v", "--verbose", action="count", default=0, help="log connections (-vv: bytes)")
    return p


def build_device(args: argparse.Namespace) -> Device:
    config = DeviceConfig.from_file(args.config) if args.config else DeviceConfig()
    if args.calibration_time:
        config.calibration_time = args.calibration_time
    if args.enable_optional_commands:
        config.optional_commands = True
    if args.state_file:
        config.state_file = args.state_file
    if args.pse_profile == "upoe":
        config.pse_defaults.setdefault("alt_capable", True)
    return Device(config)


async def run(args: argparse.Namespace, device: Optional[Device] = None) -> None:
    device = device or build_device(args)
    factory = make_session_factory(
        device, lf_terminates=args.lf_terminates, normalize_eol=not args.raw_eol
    )
    servers = []
    pty_endpoint = None
    if not args.no_tcp:
        servers.append(await start_tcp(factory, args.bind, args.port, args.greeting))
    if args.pty:
        pty_endpoint = PtyEndpoint(factory(), args.pty, args.greeting, args.pty_mode)
        print(f"pty serial port: {pty_endpoint.start()}", flush=True)
    if not servers and not pty_endpoint:
        raise SystemExit("nothing to do: TCP disabled and no --pty given")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    print("RT-PoE4N simulator ready", flush=True)
    try:
        await stop.wait()
    finally:
        for server in servers:
            server.close()
        if pty_endpoint:
            pty_endpoint.close()


def main(argv: Optional[list] = None) -> int:
    args = build_parser().parse_args(argv)
    level = logging.WARNING - 10 * min(args.verbose, 2)
    logging.basicConfig(level=level, format="%(asctime)s %(name)s %(message)s", stream=sys.stderr)
    try:
        asyncio.run(run(args))
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0

