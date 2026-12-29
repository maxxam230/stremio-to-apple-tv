ho"""Checks the lock that keeps the tests away from the home network, and so from a real Apple TV."""
import only_this_pc  # first: it locks the network and the settings file
import asyncio
import os
import socket
import unittest

import aiohttp
import pyatv
from zeroconf.asyncio import AsyncZeroconf

import base

ELSEWHERE = "192.0.2.1"  # an address that exists only for documentation


class Lock(unittest.IsolatedAsyncioTestCase):
    async def test_no_search_for_apple_tvs(self):
        for use in (pyatv.scan, pyatv.connect, pyatv.pair, AsyncZeroconf):
            with self.assertRaises(only_this_pc.NotAllowed):
                use()

    async def test_no_connection_to_another_device(self):
        async with aiohttp.ClientSession() as session:
            with self.assertRaises(only_this_pc.NotAllowed):
                await session.get(f"http://{ELSEWHERE}/", timeout=aiohttp.ClientTimeout(total=2))
        with socket.socket() as s, self.assertRaises(only_this_pc.NotAllowed):
            s.connect((ELSEWHERE, 80))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s, self.assertRaises(only_this_pc.NotAllowed):
            s.sendto(b"", (ELSEWHERE, 80))

    async def test_this_pc_still_works(self):
        server = await asyncio.start_server(lambda _reader, writer: writer.close(), "127.0.0.1", 0)
        _, writer = await asyncio.open_connection(*server.sockets[0].getsockname())
        writer.close()
        server.close()

    def test_the_real_settings_stay_out(self):
        self.assertEqual(str(base.CONFIG_FILE), os.environ["CONFIG"])
        self.assertEqual(base.CONFIG["tvs"], [])


if __name__ == "__main__":
    unittest.main()
