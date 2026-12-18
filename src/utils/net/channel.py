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

"""Channel preamble: the first 4 bytes of every connection to the data port.

One port carries both sessions (mutual TLS) and pairing (CPace); the preamble
says which. It is plaintext and grants nothing, since each channel
authenticates on its own.

    b"PE"     magic
    version   1 byte
    channel   1 byte
"""

import asyncio
import socket
import ssl
import struct
from enum import IntEnum
from typing import Optional, Tuple

MAGIC = b"PE"
VERSION = 1
_PREAMBLE = struct.Struct("!2sBB")
PREAMBLE_SIZE = _PREAMBLE.size


class Channel(IntEnum):
    SESSION = 1
    PAIRING = 2


def encode(channel: Channel) -> bytes:
    return _PREAMBLE.pack(MAGIC, VERSION, channel)


def decode(data: bytes) -> Optional[Channel]:
    """The channel named by a preamble, or None if it is not ours."""
    if len(data) != PREAMBLE_SIZE:
        return None
    magic, version, channel = _PREAMBLE.unpack(data)
    if magic != MAGIC or version != VERSION:
        return None
    try:
        return Channel(channel)
    except ValueError:
        return None


async def read_channel(sock: socket.socket, timeout: float) -> Optional[Channel]:
    """Read exactly the preamble from a non-blocking socket.

    Never reads past it: the next bytes belong to TLS or to pairing. Returns
    None on a bad preamble, end of stream or timeout.
    """
    loop = asyncio.get_running_loop()
    data = b""

    async def _read() -> bool:
        nonlocal data
        while len(data) < PREAMBLE_SIZE:
            chunk = await loop.sock_recv(sock, PREAMBLE_SIZE - len(data))
            if not chunk:
                return False
            data += chunk
        return True

    try:
        if not await asyncio.wait_for(_read(), timeout):
            return None
    except (asyncio.TimeoutError, OSError):
        return None
    return decode(data)


async def open_channel(
    host: str,
    port: int,
    channel: Channel,
    ssl_context: Optional[ssl.SSLContext] = None,
    local_addr: Optional[Tuple[str, int]] = None,
) -> Tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Connect, send the preamble, then hand the socket to TLS when given.

    TLS starts on the already connected socket, so no ``start_tls`` upgrade
    is needed. Errors are the ones of ``asyncio.open_connection``.
    """
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    error: Optional[OSError] = None
    for family, kind, proto, _, address in infos:
        sock = socket.socket(family, kind, proto)
        sock.setblocking(False)
        try:
            if local_addr is not None:
                sock.bind(local_addr)
            await loop.sock_connect(sock, address)
        except OSError as e:  # try the next address
            sock.close()
            error = e
            continue
        except BaseException:
            sock.close()
            raise
        try:
            await loop.sock_sendall(sock, encode(channel))
            return await asyncio.open_connection(
                sock=sock,
                ssl=ssl_context,
                server_hostname=host if ssl_context is not None else None,
            )
        except BaseException:
            sock.close()
            raise
    raise error or OSError(f"Cannot resolve {host}")
