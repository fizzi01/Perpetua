#  Perpetua - open-source and cross-platform KVM software.
#  Copyright (c) 2026 Federico Izzi.
#
#  This program is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program.  If not, see <https://www.gnu.org/licenses/>.
#

"""Listener of the data port: sessions and pairing on one port.

Each connection opens with a channel preamble (``utils.net.channel``), read
only here. Sessions get mutual TLS and are handed out with the verified peer
identity, or stay plaintext when TLS is off; pairing connections are handed
out in plaintext, CPace protects them.

The handshake runs here, not inside ``start_server(ssl=...)``: there a rejected
client certificate fails before any callback exists and asyncio drops the error.
``start_tls`` is avoided because it is broken on upstream uvloop.
"""

import asyncio
import collections
import errno
import os
import socket
import ssl
import sys
from typing import Awaitable, Callable, Optional

from utils import BackgroundTasks
from utils.crypto.identity import device_id_from_der
from utils.logging import get_logger
from utils.net.channel import Channel, read_channel

# OpenSSL X509_V_ERR_DEPTH_ZERO_SELF_SIGNED_CERT: the peer certificate is not pinned.
X509_V_ERR_UNPAIRED = 18

# Transient accept() errors, retried like asyncio does.
_ACCEPT_RESOURCE_ERRNOS = frozenset(
    {errno.EMFILE, errno.ENFILE, errno.ENOBUFS, errno.ENOMEM}
)
ACCEPT_RETRY_DELAY = 1.0

ConnectionCallback = Callable[
    [asyncio.StreamReader, asyncio.StreamWriter, Optional[str], tuple], Awaitable[None]
]
RejectedCallback = Callable[[tuple, str], Awaitable[None]]
PairingCallback = Callable[
    [asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]
]


class DataListener:
    """Accept sessions, with the peer device id under TLS, and pairing."""

    HANDSHAKE_TIMEOUT = 5.0
    # The per-IP limit is what protects: a client probes every advertised
    # address at once, so excess connections wait for a slot instead of being
    # dropped. The global limit only guards file descriptors.
    PER_IP_SLOTS = 2
    PER_IP_PENDING = 32
    GLOBAL_PENDING = 128
    WAIT_BUDGET = 1.0
    BACKLOG = 100

    def __init__(
        self,
        host: str,
        port: int,
        ssl_context: Optional[ssl.SSLContext],
        on_connection: ConnectionCallback,
        on_rejected: RejectedCallback,
        on_pairing: Optional[PairingCallback] = None,
    ):
        self._host = host
        self._port = port
        self._ssl_context = ssl_context
        self._on_connection = on_connection
        self._on_rejected = on_rejected
        self.on_pairing = on_pairing
        # Own task set: stop() cancels it, which must not touch daemon tasks.
        self._bg_tasks = BackgroundTasks()
        self._pending: collections.Counter[str] = collections.Counter()
        self._pending_total = 0
        self._slots: dict[str, asyncio.Semaphore] = {}
        self._sock: Optional[socket.socket] = None
        self._accept_task: Optional[asyncio.Task] = None
        self._running = False
        self._logger = get_logger(self.__class__.__name__)

    @property
    def port(self) -> int:
        """Bound port, useful when listening on port 0."""
        return self._sock.getsockname()[1] if self._sock else self._port

    def set_ssl_context(self, ssl_context: Optional[ssl.SSLContext]) -> None:
        """Use a new context for the next handshakes (e.g. after a revocation)."""
        self._ssl_context = ssl_context

    async def start(self) -> None:
        self._sock = self._bind()
        self._running = True
        self._accept_task = self._bg_tasks.spawn(
            self._accept_loop(), name="data-accept"
        )

    async def stop(self) -> None:
        self._running = False
        if self._accept_task:
            self._accept_task.cancel()
        if self._sock:
            self._sock.close()
        await self._bg_tasks.drain(cancel=True)

    def _bind(self) -> socket.socket:
        # normalize_bind_host guarantees an IPv4 literal or 0.0.0.0.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Same policy as asyncio: on Windows SO_REUSEADDR lets others take the port.
        if os.name == "posix" and sys.platform != "cygwin":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((self._host, self._port))
            sock.listen(self.BACKLOG)
        except OSError:
            sock.close()
            raise
        sock.setblocking(False)
        return sock

    async def _accept_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while self._running:
            try:
                conn, addr = await loop.sock_accept(self._sock)
            except (BlockingIOError, InterruptedError, ConnectionAbortedError):
                continue
            except OSError as e:
                # Never let accept() errors end the loop.
                if not self._running:
                    return
                if e.errno in _ACCEPT_RESOURCE_ERRNOS:
                    self._logger.warning("Out of resources on accept", error=str(e))
                    await asyncio.sleep(ACCEPT_RETRY_DELAY)
                else:
                    self._logger.error("Accept failed", error=str(e))
                    await asyncio.sleep(0.1)
                continue

            conn.setblocking(False)
            ip = addr[0]
            if (
                self._pending_total >= self.GLOBAL_PENDING
                or self._pending[ip] >= self.PER_IP_PENDING
            ):
                conn.close()
                continue
            self._pending_total += 1
            self._pending[ip] += 1
            self._bg_tasks.spawn(self._admit(conn, addr), name=f"data:{ip}")

    async def _admit(self, conn: socket.socket, addr: tuple) -> None:
        ip = addr[0]
        slots = self._slots.get(ip)
        if slots is None:
            slots = self._slots[ip] = asyncio.Semaphore(self.PER_IP_SLOTS)
        result = None
        try:
            try:
                await asyncio.wait_for(slots.acquire(), self.WAIT_BUDGET)
            except asyncio.TimeoutError:
                conn.close()
                return
            try:
                result = await self._open(conn, addr)
            finally:
                slots.release()
        finally:
            # Freed when the handshake ends, not the session.
            self._pending_total -= 1
            self._pending[ip] -= 1
            if self._pending[ip] == 0:
                del self._pending[ip]
                self._slots.pop(ip, None)
        if result is None:
            return
        channel, reader, writer, peer_id = result
        if channel is Channel.PAIRING:
            await self.on_pairing(reader, writer)
        else:
            await self._on_connection(reader, writer, peer_id, addr)

    async def _open(self, conn: socket.socket, addr: tuple):
        """Read the preamble, then open the channel it names."""
        channel = await read_channel(conn, self.HANDSHAKE_TIMEOUT)
        if channel is Channel.PAIRING and self.on_pairing is not None:
            stream = await self._plain(conn, addr)
        elif channel is Channel.SESSION and self._ssl_context is None:
            stream = await self._plain(conn, addr)
        elif channel is Channel.SESSION:
            stream = await self._handshake(conn, addr)
        else:
            # TCP probe, foreign traffic or pairing while it is unavailable.
            self._logger.debug("No usable channel", address=addr)
            conn.close()
            return None
        return None if stream is None else (channel, *stream)

    async def _plain(self, conn: socket.socket, addr: tuple):
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(loop=loop)
        protocol = asyncio.StreamReaderProtocol(reader, loop=loop)
        try:
            transport, _ = await loop.connect_accepted_socket(lambda: protocol, conn)
        except OSError as e:
            self._logger.debug("Connection lost", address=addr, error=str(e))
            conn.close()
            return None
        return reader, asyncio.StreamWriter(transport, protocol, reader, loop), None

    async def _handshake(self, conn: socket.socket, addr: tuple):
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(loop=loop)
        protocol = asyncio.StreamReaderProtocol(reader, loop=loop)
        try:
            transport, _ = await loop.connect_accepted_socket(
                lambda: protocol,
                conn,
                ssl=self._ssl_context,
                ssl_handshake_timeout=self.HANDSHAKE_TIMEOUT,
            )
        except ssl.SSLCertVerificationError as e:  # before SSLError, its parent
            if e.verify_code == X509_V_ERR_UNPAIRED:
                self._logger.warning(
                    "Rejected a device that is not paired", address=addr
                )
                await self._on_rejected(addr, "untrusted device")
            else:
                self._logger.warning(
                    "Rejected peer certificate", address=addr, reason=e.verify_message
                )
                await self._on_rejected(addr, "certificate rejected")
            conn.close()
            return None
        except ssl.SSLError as e:
            if e.reason == "PEER_DID_NOT_RETURN_A_CERTIFICATE":
                self._logger.info("TLS client without a device identity", address=addr)
            else:
                self._logger.debug("Non-TLS traffic", address=addr, reason=e.reason)
            conn.close()
            return None
        except OSError as e:
            # Timeout, TCP probe or a client that does not trust us: the server
            # cannot tell them apart, and probes are frequent.
            self._logger.debug(
                "TLS handshake did not complete", address=addr, error=type(e).__name__
            )
            conn.close()
            return None

        der = transport.get_extra_info("ssl_object").getpeercert(binary_form=True)
        writer = asyncio.StreamWriter(transport, protocol, reader, loop)
        return reader, writer, (device_id_from_der(der) if der else None)
