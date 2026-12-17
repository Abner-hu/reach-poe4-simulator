"""Transports exposing the simulated serial console: TCP sockets and a pty."""

from __future__ import annotations

import asyncio
import logging
import os
import tty
from typing import Callable, Optional

from .device import Device
from .session import Session

log = logging.getLogger("poe4sim")

SessionFactory = Callable[[], Session]


async def play(session: Session, chunks: list, write: Callable[[bytes], None]) -> None:
    """Write feed() chunks honouring their delays; input is dropped meanwhile."""
    if not any(delay for delay, _ in chunks):
        for _, data in chunks:
            write(data)
        return
    session.busy = True
    try:
        for delay, data in chunks:
            if delay:
                await asyncio.sleep(delay)
            write(data)
    finally:
        session.busy = False


class _Console:
    """Glue between a byte transport and a Session."""

    def __init__(self, session: Session, write: Callable[[bytes], None], name: str):
        self.session = session
        self.write = write
        self.name = name
        self._tasks: set = set()

    def start(self, greeting: str) -> None:
        self._submit(self.session.greeting(greeting))

    def data(self, data: bytes) -> None:
        chunks = self.session.feed(data)
        if log.isEnabledFor(logging.DEBUG):
            log.debug("%s rx %r", self.name, data)
        self._submit(chunks)

    def _submit(self, chunks: list) -> None:
        if not chunks:
            return
        if any(delay for delay, _ in chunks):
            self.session.busy = True
            task = asyncio.ensure_future(play(self.session, chunks, self.write))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        else:
            for _, data in chunks:
                self.write(data)

    def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()


class _TcpProtocol(asyncio.Protocol):
    def __init__(self, make_session: SessionFactory, greeting: str):
        self._make_session = make_session
        self._greeting = greeting
        self._console: Optional[_Console] = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        peer = transport.get_extra_info("peername")
        log.info("tcp client connected: %s", peer)
        self._console = _Console(self._make_session(), transport.write, f"tcp:{peer}")
        self._console.start(self._greeting)

    def data_received(self, data: bytes) -> None:
        self._console.data(data)

    def connection_lost(self, exc: Optional[Exception]) -> None:
        log.info("tcp client disconnected: %s", self._console.name)
        self._console.close()


async def start_tcp(
    make_session: SessionFactory, host: str, port: int, greeting: str = "none"
) -> asyncio.AbstractServer:
    loop = asyncio.get_running_loop()
    server = await loop.create_server(
        lambda: _TcpProtocol(make_session, greeting), host, port, reuse_address=True
    )
    log.info("listening on tcp %s", ", ".join(str(s.getsockname()) for s in server.sockets))
    return server


class PtyEndpoint:
    """A pseudo terminal whose slave side acts as the tester's serial port."""

    def __init__(
        self,
        session: Session,
        link: Optional[str] = None,
        greeting: str = "none",
        mode: Optional[int] = None,
    ):
        self.session = session
        self.link = link
        self.greeting = greeting
        self.mode = mode
        self.slave_path: Optional[str] = None
        self._master = -1
        self._slave = -1
        self._console: Optional[_Console] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def start(self) -> str:
        self._loop = asyncio.get_running_loop()
        self._master, self._slave = os.openpty()
        tty.setraw(self._slave)
        os.set_blocking(self._master, False)
        self.slave_path = os.ttyname(self._slave)
        if self.mode is not None:
            os.chmod(self.slave_path, self.mode)
        if self.link:
            self._replace_link()
        self._console = _Console(self.session, self._write, "pty")
        self._loop.add_reader(self._master, self._on_readable)
        log.info("pty ready: %s%s", self.slave_path, f" -> {self.link}" if self.link else "")
        self._console.start(self.greeting)
        return self.link or self.slave_path

    def _replace_link(self) -> None:
        if os.path.islink(self.link) or os.path.exists(self.link):
            os.unlink(self.link)
        os.symlink(self.slave_path, self.link)

    def _on_readable(self) -> None:
        try:
            data = os.read(self._master, 4096)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            return
        if data:
            self._console.data(data)

    def _write(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            try:
                sent = os.write(self._master, view)
            except (BlockingIOError, InterruptedError):
                log.warning("pty output buffer full, dropping %d bytes", len(view))
                return
            except OSError:
                return
            view = view[sent:]

    def close(self) -> None:
        if self._console:
            self._console.close()
        if self._loop and self._master >= 0:
            self._loop.remove_reader(self._master)
        for fd in (self._master, self._slave):
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self._master = self._slave = -1
        if self.link and os.path.islink(self.link):
            try:
                os.unlink(self.link)
            except OSError:
                pass


def make_session_factory(device: Device, **session_kwargs) -> SessionFactory:
    return lambda: Session(device, **session_kwargs)
