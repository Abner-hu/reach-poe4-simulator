import asyncio
import os
import tempfile
import time
import unittest

from poe4sim.device import Device, DeviceConfig
from poe4sim.server import PtyEndpoint, make_session_factory, start_tcp


async def read_until(read, marker: bytes, timeout: float = 5.0) -> bytes:
    buf = b""
    deadline = time.monotonic() + timeout
    while marker not in buf:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError(f"timeout waiting for {marker!r}, got {buf!r}")
        buf += await asyncio.wait_for(read(), remaining)
    return buf


class TestTcp(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.device = Device(DeviceConfig(calibration_time=0.24))
        self.factory = make_session_factory(self.device)
        self.server = await start_tcp(self.factory, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
        self.server.close()
        await asyncio.wait_for(self.server.wait_closed(), 5)

    async def connect(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        self.writers.append(writer)
        return reader, writer

    async def command(self, reader, writer, line: bytes, prompt=b"RT-PoE4>") -> bytes:
        writer.write(line + b"\r")
        await writer.drain()
        return await read_until(lambda: reader.read(4096), prompt)

    async def test_command_roundtrip(self):
        reader, writer = await self.connect()
        out = await self.command(reader, writer, b"p9 cl 3")
        self.assertEqual(out, b"p9 cl 3\r\n:p9 class 3\r\nRT-PoE4>")

    async def test_no_output_before_first_input(self):
        reader, _ = await self.connect()
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(reader.read(1), 0.3)

    async def test_clients_share_the_device(self):
        r1, w1 = await self.connect()
        r2, w2 = await self.connect()
        await self.command(r1, w1, b"hostname bench", b"bench>")
        await self.command(r1, w1, b"p2 conn on", b"bench>")
        w2.write(b"p2 conn\r")
        await w2.drain()
        out = await read_until(lambda: r2.read(4096), b"bench>")
        self.assertIn(b":p2 Connect Sig 1", out)

    async def test_boot_plays_calibration_and_drops_input(self):
        reader, writer = await self.connect()
        start = time.monotonic()
        writer.write(b"*boot\r")
        await writer.drain()
        await asyncio.sleep(0.05)
        writer.write(b"echo dropped\r")
        await writer.drain()
        out = await read_until(lambda: reader.read(4096), b"Autocal OK\r\n\r\nRT-PoE4>")
        elapsed = time.monotonic() - start
        self.assertGreaterEqual(elapsed, 0.2)
        self.assertNotIn(b"dropped", out)
        self.assertIn(b"Calibrating all ports..", out)
        out = await self.command(reader, writer, b"echo alive")
        self.assertIn(b"alive", out)


class TestPty(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.link = os.path.join(self.tmp.name, "ttyPOE4")
        self.device = Device()
        self.endpoint = PtyEndpoint(make_session_factory(self.device)(), self.link, mode=0o666)
        self.endpoint.start()
        self.fd = os.open(self.link, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        self.loop = asyncio.get_running_loop()

    async def asyncTearDown(self):
        os.close(self.fd)
        self.endpoint.close()
        self.tmp.cleanup()

    async def read(self) -> bytes:
        fut = self.loop.create_future()

        def ready():
            self.loop.remove_reader(self.fd)
            try:
                fut.set_result(os.read(self.fd, 4096))
            except BlockingIOError:
                fut.set_result(b"")

        self.loop.add_reader(self.fd, ready)
        return await fut

    async def command(self, line: bytes, prompt: bytes = b"RT-PoE4>") -> bytes:
        os.write(self.fd, line + b"\r")
        return await read_until(self.read, prompt)

    async def test_link_points_at_a_tty(self):
        self.assertTrue(os.path.islink(self.link))
        self.assertEqual(os.stat(self.link).st_mode & 0o777, 0o666)
        self.assertTrue(os.isatty(self.fd))

    async def test_command_roundtrip(self):
        out = await self.command(b"version")
        self.assertIn(b"Reach PoE Tester Model RT-PoE4N/24", out)
        out = await self.command(b"p1 meas2")
        self.assertEqual(out, b"p1 meas2\r\n:p1 0.0V, 0.0V\r\nRT-PoE4>")

    async def test_survives_client_reopen(self):
        await self.command(b"hostname x", b"x>")
        os.close(self.fd)
        self.fd = os.open(self.link, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        os.write(self.fd, b"echo again\r")
        out = await read_until(self.read, b"x>")
        self.assertIn(b"again", out)

    async def test_close_removes_link(self):
        self.endpoint.close()
        self.assertFalse(os.path.lexists(self.link))
        self.endpoint = PtyEndpoint(make_session_factory(self.device)())


if __name__ == "__main__":
    unittest.main()
