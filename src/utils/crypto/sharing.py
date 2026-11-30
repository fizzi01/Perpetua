"""
Secure certificate sharing system with OTP-derived AES-GCM encryption
"""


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

import asyncio
import hmac
import os
import secrets
import struct
import time
from typing import Optional, Tuple, Callable, Awaitable, Dict

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from utils.crypto import cpace
from utils.crypto.identity import DeviceIdentity
from utils.crypto.trust import ROLE_CLIENT, ROLE_SERVER, TrustStore
from utils.logging import Logger, get_logger

OTP_LENGTH = 6

# Request lines on the plaintext pairing channel.
REQ_REQUEST_PAIRING = "REQUEST_PAIRING"
REQ_PAIR_DEVICE = "PAIR_DEVICE"
RESP_OK = "OK"
RESP_ERROR = "ERROR"
ERR_NO_ACTIVE_OTP = "NO_ACTIVE_OTP"
ERR_OTP_EXPIRED = "OTP_EXPIRED"
ERR_RATE_LIMITED = "RATE_LIMITED"
ERR_UNKNOWN_REQUEST = "UNKNOWN_REQUEST"
# The client proved a wrong OTP.
ERR_INVALID_OTP = "INVALID_OTP"
# Too many wrong-OTP attempts: the active OTP has been invalidated.
ERR_TOO_MANY_ATTEMPTS = "TOO_MANY_ATTEMPTS"
# Malformed message or invalid point.
ERR_PROTOCOL = "PROTOCOL"
# The peer certificate could not be pinned.
ERR_PAIRING_FAILED = "PAIRING_FAILED"
# The server did not prove the OTP: it is not the one shown to the user.
ERR_SERVER_NOT_VERIFIED = "SERVER_NOT_VERIFIED"
# Returned when a pairing_request_callback raises (e.g. GUI not reachable).
# The fresh OTP generated for the request is invalidated server-side so it
# cannot be guessed in the 6-digit window.
ERR_CALLBACK_FAILED = "CALLBACK_FAILED"

HDR_HOSTNAME = "HOSTNAME"

# Read at most this many bytes before the first newline on a pre-auth connection,
# to avoid a hostile client tying up resources with a never-ending header.
_MAX_HEADER_BYTES = 1024
# Wrong-OTP attempts allowed before the OTP is burned. Each attempt is one
# online guess: the PAKE gives no offline test.
MAX_OTP_ATTEMPTS = 5
# Default per-IP cooldown between pairing requests (seconds).
DEFAULT_PAIRING_COOLDOWN = 5.0
# Default number of adjacent ports to try if the preferred one is occupied.
# Set to 0 to disable fallback and fail fast.
DEFAULT_PORT_FALLBACK_RANGE = 10

# Pairing v2: CPace-X25519-SHA512 on the OTP, then each side sends its
# certificate encrypted under the session key. Frames are a 4-byte big-endian
# length and a payload; the server prefixes each reply with a status byte.
PAIR_CHANNEL_ID = b"perpetua-pair-v2"
_AD_CLIENT = b"client"
_AD_SERVER = b"server"
_CLIENT_CERT_LABEL = b"client-cert|"
_SERVER_CERT_LABEL = b"server-cert|"
_SID_BYTES = 16
_NONCE_BYTES = 12
_TAG_BYTES = 64
_MAX_FRAME_BYTES = 16384
_STATUS_OK = b"\x00"
_STATUS_ERROR = b"\x01"
# Upper bound for each read on the pairing channel.
_READ_TIMEOUT = 5.0


class PairingRefused(Exception):
    """The server answered with an error code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class _PairingSession:
    """Keys shared by both sides after the CPace exchange."""

    def __init__(self, sid: bytes, k: bytes, ya: bytes, yb: bytes):
        self._sid = sid
        self._transcript = cpace.transcript_ir(ya, _AD_CLIENT, yb, _AD_SERVER)
        self._isk = cpace.session_key(sid, k, self._transcript)
        key = HKDF(hashes.SHA256(), 32, None, PAIR_CHANNEL_ID + b"|enc").derive(
            self._isk
        )
        self._aead = AESGCM(key)

    def tag(self, y: bytes, ad: bytes) -> bytes:
        return cpace.confirmation_tag(self._isk, self._sid, y, ad)

    def seal(self, data: bytes, label: bytes) -> bytes:
        # The transcript in the AAD binds the certificate to this run.
        nonce = os.urandom(_NONCE_BYTES)
        return nonce + self._aead.encrypt(nonce, data, label + self._transcript)

    def open(self, sealed: bytes, label: bytes) -> bytes:
        nonce, data = sealed[:_NONCE_BYTES], sealed[_NONCE_BYTES:]
        return self._aead.decrypt(nonce, data, label + self._transcript)


def _ephemeral(otp: str, sid: bytes) -> Tuple[bytes, bytes]:
    """Return (scalar, public share) for one run."""
    generator = cpace.calculate_generator(otp.encode(), PAIR_CHANNEL_ID, sid)
    scalar = cpace.sample_scalar()
    return scalar, cpace.scalar_mult(scalar, generator)


async def _write_frame(writer: asyncio.StreamWriter, payload: bytes) -> None:
    writer.write(struct.pack("!I", len(payload)) + payload)
    await writer.drain()


async def _read_frame(reader: asyncio.StreamReader) -> bytes:
    header = await asyncio.wait_for(reader.readexactly(4), _READ_TIMEOUT)
    (size,) = struct.unpack("!I", header)
    if size > _MAX_FRAME_BYTES:
        raise ValueError("pairing frame too large")
    return await asyncio.wait_for(reader.readexactly(size), _READ_TIMEOUT)


async def _reply(writer: asyncio.StreamWriter, payload: bytes) -> None:
    await _write_frame(writer, _STATUS_OK + payload)


async def _read_reply(reader: asyncio.StreamReader) -> bytes:
    frame = await _read_frame(reader)
    status, payload = frame[:1], frame[1:]
    if status == _STATUS_ERROR:
        raise PairingRefused(payload.decode("ascii", errors="replace"))
    if status != _STATUS_OK:
        raise ValueError("unknown pairing status")
    return payload


# Error class
class CertificateSharingError(Exception):
    """Custom exception for certificate sharing errors"""

    pass


class CertificateReceiveError(Exception):
    """Custom exception for certificate receiver errors"""

    pass


class CertificateSharing:
    """
    Server side of device pairing.

    Runs a plaintext listener where clients ask for an OTP and then prove it
    with CPace. On success both sides pin each other's device certificate.
    """

    def __init__(
        self,
        identity: DeviceIdentity,
        trust: TrustStore,
        host: str = "0.0.0.0",
        port: int = 5556,
        timeout: int = 10,
        pairing_request_callback: Optional[
            Callable[[Dict[str, str]], Awaitable[None]]
        ] = None,
        paired_callback: Optional[Callable[[str, str], Awaitable[None]]] = None,
        pairing_cooldown: float = DEFAULT_PAIRING_COOLDOWN,
        port_fallback_range: int = DEFAULT_PORT_FALLBACK_RANGE,
    ):
        """
        Initialize the pairing listener.

        Args:
            identity: This device's identity, sent to paired clients
            trust: Store where paired clients are pinned
            host: Host address for temporary server
            port: Port for temporary server
            timeout: Default OTP validity window in seconds (default: 10)
            pairing_request_callback: Optional async callback invoked whenever a
                client sends ``REQUEST_PAIRING``. Receives a dict with keys
                ``peer_ip``, ``peer_port``, ``hostname`` (best-effort, may be
                empty), ``otp`` and ``timeout``. The callback is awaited before
                replying to the client.
            paired_callback: Optional async callback awaited after a client is
                pinned, with its device id and IP.
            pairing_cooldown: Per-IP minimum seconds between pairing requests.
                Set to 0 to disable rate-limiting.
            port_fallback_range: How many adjacent ports to try if the
                preferred one is busy. Set to 0 to disable fallback and fail
                fast. The actually bound port is exposed via
                :meth:`get_actual_port`.
        """
        self._identity = identity
        self._trust = trust
        self._host = host
        self._port = port
        self._actual_port: Optional[int] = None
        self._port_fallback_range = max(0, port_fallback_range)
        self._timeout = timeout

        self._otp: Optional[str] = None
        self._otp_expiry: Optional[float] = None
        # Wrong-OTP attempts against the current OTP.
        self._otp_attempts = 0
        self._server: Optional[asyncio.Server] = None
        self._running = False
        self._shared = False
        self._service_mode = False
        # OTP is regenerated on each request unless still valid. The lock keeps
        # concurrent pairing requests from racing each other.
        self._otp_lock = asyncio.Lock()
        self._auto_shutdown_task: Optional[asyncio.Task] = None

        self._pairing_request_callback = pairing_request_callback
        self._paired_callback = paired_callback
        self._pairing_cooldown = max(0.0, pairing_cooldown)
        self._last_request_at: Dict[str, float] = {}

        self._logger = get_logger(self.__class__.__name__)

    def set_pairing_request_callback(
        self,
        callback: Optional[Callable[[Dict[str, str]], Awaitable[None]]],
    ) -> None:
        """Update the pairing request callback. Safe to call at any time."""
        self._pairing_request_callback = callback

    def get_actual_port(self) -> Optional[int]:
        """Return the port the listener actually bound (post-fallback)."""
        return self._actual_port

    async def _bind_with_fallback(self) -> Optional[asyncio.Server]:
        """Try the preferred port, then walk forward through adjacent ports.

        Returns the asyncio.Server on success, or None if every candidate
        port in ``[port, port + port_fallback_range]`` was busy. Logs each
        attempt so the admin can see why we moved on.
        """
        last_err: Optional[OSError] = None
        for offset in range(self._port_fallback_range + 1):
            candidate = self._port + offset
            try:
                server = await asyncio.start_server(
                    self._handle_client, self._host, candidate
                )
                if offset > 0:
                    self._logger.log(
                        f"Preferred port {self._port} busy; "
                        f"using fallback port {candidate}",
                        Logger.WARNING,
                    )
                self._actual_port = server.sockets[0].getsockname()[1]
                return server
            except OSError as e:
                # errno 48 on macOS, 98 on Linux, 10048 on Windows
                if (
                    e.errno in (48, 98, 10048)
                    or "address already in use" in str(e).lower()
                ):
                    last_err = e
                    self._logger.log(
                        f"Port {candidate} busy; trying next fallback",
                        Logger.DEBUG,
                    )
                    continue
                # Unrelated OS error: don't try further candidates.
                self._logger.log(
                    f"Failed to bind {self._host}:{candidate} ({e})",
                    Logger.ERROR,
                )
                raise
        if last_err is not None:
            self._logger.log(
                f"All {self._port_fallback_range + 1} candidate ports "
                f"({self._port}..{self._port + self._port_fallback_range}) "
                f"are occupied",
                Logger.ERROR,
            )
        return None

    @staticmethod
    def _generate_otp() -> str:
        """Generate a secure OTP_LENGHT-digit OTP"""
        return "".join([str(secrets.randbelow(10)) for _ in range(OTP_LENGTH)])

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ):
        """Dispatch one pre-auth connection on the pairing port."""
        addr = writer.get_extra_info("peername")
        peer_ip = addr[0] if addr else "unknown"
        peer_port = addr[1] if addr and len(addr) > 1 else 0
        self._logger.info("Pairing client connected", address=addr)

        try:
            request_type, headers = await self._read_request(reader)

            if request_type == REQ_REQUEST_PAIRING:
                await self._handle_pairing_request(writer, peer_ip, peer_port, headers)
            elif request_type == REQ_PAIR_DEVICE:
                await self._handle_pair_device(reader, writer, addr, headers)
            elif request_type is not None:
                self._logger.log(
                    f"Unknown request '{request_type}' from {addr}", Logger.WARNING
                )
                writer.write(f"{RESP_ERROR}:{ERR_UNKNOWN_REQUEST}\n".encode("utf-8"))
                await writer.drain()

        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError):
            self._logger.info("Pairing client left early", address=addr)
        except Exception as e:
            self._logger.error("Error handling client", address=addr, error=str(e))
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def _read_request(
        self, reader: asyncio.StreamReader
    ) -> Tuple[Optional[str], Dict[str, str]]:
        """
        Read a request from a client connection.

        Returns a tuple of (request_type, headers). ``request_type`` is None
        when the client sends nothing usable.
        """
        try:
            first = await asyncio.wait_for(reader.readuntil(b"\n"), _READ_TIMEOUT)
        except (
            asyncio.IncompleteReadError,
            asyncio.TimeoutError,
            asyncio.LimitOverrunError,
        ):
            return None, {}

        request_type = first.decode("utf-8", errors="replace").strip().upper()
        if not request_type:
            return None, {}

        headers: Dict[str, str] = {}
        # Read additional header lines until an empty line (request terminator).
        # Bail out if the cumulative size grows beyond _MAX_HEADER_BYTES.
        consumed = len(first)
        while True:
            try:
                line = await asyncio.wait_for(reader.readuntil(b"\n"), _READ_TIMEOUT)
            except (asyncio.IncompleteReadError, asyncio.TimeoutError):
                break
            consumed += len(line)
            if consumed > _MAX_HEADER_BYTES:
                break
            decoded = line.decode("utf-8", errors="replace").strip()
            if not decoded:
                break
            if ":" in decoded:
                key, _, value = decoded.partition(":")
                headers[key.strip().upper()] = value.strip()

        return request_type, headers

    async def _handle_pairing_request(
        self,
        writer: asyncio.StreamWriter,
        peer_ip: str,
        peer_port: int,
        headers: Dict[str, str],
    ) -> None:
        # Per-IP rate limit: protect the server admin from OTP-spam DoS.
        now = time.time()
        last = self._last_request_at.get(peer_ip, 0.0)
        if self._pairing_cooldown > 0 and (now - last) < self._pairing_cooldown:
            remaining = self._pairing_cooldown - (now - last)
            self._logger.log(
                f"Pairing request from {peer_ip} rate-limited "
                f"({remaining:.1f}s remaining)",
                Logger.WARNING,
            )
            writer.write(
                f"{RESP_ERROR}:{ERR_RATE_LIMITED}:{int(remaining) + 1}\n".encode(
                    "utf-8"
                )
            )
            await writer.drain()
            return
        self._last_request_at[peer_ip] = now

        async with self._otp_lock:
            otp_was_active = self._is_otp_valid()
            if not otp_was_active:
                self._otp = self._generate_otp()
                self._otp_expiry = time.time() + self._timeout
                self._otp_attempts = 0
                self._shared = False
                self._logger.info(
                    "Generated OTP for pairing request",
                    valid_seconds=self._timeout,
                    peer_ip=peer_ip,
                )
            otp = self._otp
            remaining = max(0, int((self._otp_expiry or 0) - time.time()))

        if self._pairing_request_callback is not None and otp is not None:
            try:
                await self._pairing_request_callback(
                    {
                        "peer_ip": peer_ip,
                        "peer_port": str(peer_port),
                        "hostname": headers.get(HDR_HOSTNAME, ""),
                        "otp": otp,
                        "timeout": str(remaining),
                        "was_active": "1" if otp_was_active else "0",
                    }
                )
            except Exception as e:
                # Surface the failure to the peer instead of silently letting
                # the client wait for an OTP that was never delivered to the
                # admin. Also invalidate the freshly-generated OTP so a brute
                # force in the 6-digit window can't backdoor in.
                self._logger.log(
                    f"pairing_request_callback failed for {peer_ip} ({e}); "
                    "denying request and invalidating OTP",
                    Logger.WARNING,
                )
                if not otp_was_active:
                    async with self._otp_lock:
                        self._otp = None
                        self._otp_expiry = None
                writer.write(f"{RESP_ERROR}:{ERR_CALLBACK_FAILED}\n".encode("utf-8"))
                await writer.drain()
                return

        writer.write(f"{RESP_OK}:{remaining}\n".encode("utf-8"))
        await writer.drain()

    async def _handle_pair_device(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        addr,
        headers: Dict[str, str],
    ) -> None:
        """Run CPace on the active OTP, then exchange the device certificates."""

        async def deny(code: str) -> None:
            self._logger.warning("Pairing rejected", address=addr, code=code)
            await _write_frame(writer, _STATUS_ERROR + code.encode("ascii"))

        async with self._otp_lock:
            otp = self._otp if self._is_otp_valid() else None
            expired = self._otp is not None
        if otp is None:
            await deny(ERR_OTP_EXPIRED if expired else ERR_NO_ACTIVE_OTP)
            return

        sid = os.urandom(_SID_BYTES)
        await _reply(writer, sid)
        ya = await _read_frame(reader)
        if len(ya) != cpace.FIELD_BYTES:
            await deny(ERR_PROTOCOL)
            return
        try:
            scalar, yb = _ephemeral(otp, sid)
            session = _PairingSession(sid, cpace.scalar_mult(scalar, ya), ya, yb)
        except cpace.CPaceAbort:
            # An invalid point is not a guess: it does not consume the OTP.
            await deny(ERR_PROTOCOL)
            return
        await _reply(writer, yb)

        frame = await _read_frame(reader)
        tag, sealed = frame[:_TAG_BYTES], frame[_TAG_BYTES:]
        async with self._otp_lock:
            if self._otp != otp:
                code = ERR_NO_ACTIVE_OTP
            elif not hmac.compare_digest(tag, session.tag(ya, _AD_CLIENT)):
                self._otp_attempts += 1
                code = ERR_INVALID_OTP
                if self._otp_attempts >= MAX_OTP_ATTEMPTS:
                    self._otp = None
                    self._otp_expiry = None
                    code = ERR_TOO_MANY_ATTEMPTS
            else:
                # One-time use, also on success.
                self._otp = None
                self._otp_expiry = None
                self._otp_attempts = 0
                code = None
        if code is not None:
            await deny(code)
            return

        try:
            client_pem = session.open(sealed, _CLIENT_CERT_LABEL)
            device_id = self._trust.add(
                client_pem, headers.get(HDR_HOSTNAME, ""), ROLE_CLIENT
            )
        except (InvalidTag, ValueError) as e:
            self._logger.warning("Cannot pin client certificate", error=str(e))
            await deny(ERR_PAIRING_FAILED)
            return

        await _reply(
            writer,
            session.tag(yb, _AD_SERVER)
            + session.seal(self._identity.cert_pem, _SERVER_CERT_LABEL),
        )
        self._shared = True
        self._logger.info("Device paired", address=addr, device_id=device_id)
        if self._paired_callback is not None:
            await self._paired_callback(device_id, addr[0] if addr else "")

    def _is_otp_valid(self) -> bool:
        """Check if OTP is still valid"""
        if not self._otp or not self._otp_expiry:
            return False
        return time.time() < self._otp_expiry

    async def start_sharing(self) -> Tuple[bool, Optional[str]]:
        """
        Start the temporary server and generate an OTP immediately.

        Use this for one-shot flows where the admin manually triggers a share
        and expects the OTP to be available right away. The server auto-shuts
        down after ``timeout`` seconds.

        Returns:
            Tuple of (success, otp). OTP is None if failed.
        """
        if self._running:
            self._logger.log("Sharing already in progress", Logger.WARNING)
            return False, None

        try:
            self._otp = self._generate_otp()
            self._otp_expiry = time.time() + self._timeout
            self._otp_attempts = 0
            self._shared = False

            server = await self._bind_with_fallback()
            if server is None:
                self._otp = None
                self._otp_expiry = None
                return False, None
            self._server = server

            self._running = True
            self._service_mode = False
            self._logger.log(
                f"Pairing server started on {self._host}:{self._actual_port}",
                Logger.INFO,
            )
            self._logger.log(
                f"OTP generated (len={len(self._otp)}, valid for {self._timeout}s)",
                Logger.INFO,
            )

            self._auto_shutdown_task = asyncio.create_task(self._auto_shutdown())

            return True, self._otp

        except Exception as e:
            self._logger.error("Failed to start sharing server", error=str(e))
            self._otp = None
            self._otp_expiry = None
            return False, None

    async def start_service(self) -> bool:
        """
        Start the pairing/cert-sharing listener in always-on mode.

        Unlike :meth:`start_sharing`, no OTP is generated up-front: the OTP is
        created lazily when a client sends ``REQUEST_PAIRING`` or the admin
        invokes :meth:`ensure_active_otp`. The listener stays up until
        :meth:`stop_sharing` is called.
        """
        if self._running:
            self._logger.log(
                "Sharing service already running, leaving as-is", Logger.DEBUG
            )
            return True

        try:
            server = await self._bind_with_fallback()
            if server is None:
                return False
            self._server = server
            self._running = True
            self._service_mode = True
            self._shared = False
            self._otp = None
            self._otp_expiry = None
            self._logger.log(
                f"Pairing service listening on {self._host}:{self._actual_port}",
                Logger.INFO,
            )
            return True
        except Exception as e:
            self._logger.error("Failed to start pairing service", error=str(e))
            return False

    async def ensure_active_otp(
        self, timeout: Optional[int] = None
    ) -> Tuple[Optional[str], int]:
        """
        Make sure an OTP is currently valid, generating one if needed.

        Args:
            timeout: Override the default validity window for the newly
                generated OTP. Ignored if an OTP is already active.

        Returns:
            Tuple of (otp, remaining_seconds). ``otp`` is None if the service
            isn't running.
        """
        if not self._running:
            return None, 0

        async with self._otp_lock:
            if self._is_otp_valid():
                remaining = int((self._otp_expiry or 0) - time.time())  # ty:ignore[unsupported-operator]
                return self._otp, max(0, remaining)

            ttl = timeout if timeout and timeout > 0 else self._timeout
            self._otp = self._generate_otp()
            self._otp_expiry = time.time() + ttl
            self._otp_attempts = 0
            self._shared = False
            self._logger.log(
                f"Generated OTP (len={len(self._otp)}, valid {ttl}s) "
                "via ensure_active_otp",
                Logger.INFO,
            )
            return self._otp, ttl

    async def _auto_shutdown(self):
        """Automatically shutdown the one-shot server after timeout."""
        try:
            await asyncio.sleep(self._timeout)
        except asyncio.CancelledError:
            return
        if self._running and not self._service_mode:
            self._logger.log(
                "Timeout reached, shutting down sharing server", Logger.INFO
            )
            await self.stop_sharing()

    async def stop_sharing(self):
        """Stop server and invalidate OTP."""
        if not self._running:
            return

        self._running = False
        self._service_mode = False

        if self._auto_shutdown_task and not self._auto_shutdown_task.done():
            self._auto_shutdown_task.cancel()
        self._auto_shutdown_task = None

        if self._server:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass

        self._otp = None
        self._otp_expiry = None

        self._logger.log("Pairing server stopped", Logger.INFO)

    def get_otp(self) -> Optional[str]:
        """
        Get current OTP if valid.

        Returns:
            OTP string if valid, None otherwise
        """
        if self._is_otp_valid():
            remaining = int(self._otp_expiry - time.time())  # ty:ignore[unsupported-operator]
            self._logger.debug("OTP still valid", remaining_seconds=remaining)
            return self._otp
        return None

    def is_sharing_active(self) -> bool:
        """Check if sharing server is running"""
        return self._running

    def was_shared(self) -> bool:
        """Check if certificate was successfully shared"""
        return self._shared


class CertificateReceiver:
    """
    Client side of device pairing.
    """

    def __init__(self, server_host: str, server_port: int = 5556, timeout: int = 10):
        """
        Initialize certificate receiver.

        Args:
            server_host: Server host address
            server_port: Server port
            timeout: Connection timeout in seconds
        """
        self._server_host = server_host
        self._server_port = server_port
        self._timeout = timeout

        self._resolved_host: Optional[str] = None

        self._logger = get_logger(self.__class__.__name__)

    def get_resolved_host(self) -> Optional[str]:
        """
        Get resolved server host after connection.

        Returns:
            Resolved host string or None if not connected
        """
        return self._resolved_host

    async def request_pairing(
        self, hostname: Optional[str] = None
    ) -> Tuple[bool, int, Optional[str]]:
        """
        Signal the server that this client wants to pair.

        The server will auto-generate an OTP and surface it to its local admin
        (e.g. on the server's GUI). The OTP itself is **not** returned over the
        wire - it must be communicated out-of-band to the human running this
        client.

        Args:
            hostname: Optional friendly name for this client, shown on the
                server side to help the admin identify the request.

        Returns:
            Tuple of (success, otp_validity_seconds, error_code).
            ``otp_validity_seconds`` is meaningful only on success; it tells
            the caller how long the user has to enter the OTP.
            ``error_code`` is set on failure. Possible values include
            ``RATE_LIMITED:<seconds>``, ``CALLBACK_FAILED`` (server admin GUI
            could not be reached so the request was denied), ``TIMEOUT`` and
            ``CONNECTION_REFUSED``.
        """
        try:
            self._logger.log(
                f"Requesting pairing from {self._server_host}:{self._server_port}",
                Logger.INFO,
            )
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self._server_host, self._server_port),
                timeout=self._timeout,
            )

            try:
                self._remember_peer(writer)
                request = f"{REQ_REQUEST_PAIRING}\n"
                if hostname:
                    request += f"{HDR_HOSTNAME}:{hostname}\n"
                request += "\n"
                writer.write(request.encode("utf-8"))
                await writer.drain()

                response = await asyncio.wait_for(
                    reader.readuntil(b"\n"), timeout=self._timeout
                )
                response = response.decode("utf-8").strip()
            finally:
                try:
                    writer.close()
                    await writer.wait_closed()
                except Exception:
                    pass

            if response.startswith(f"{RESP_OK}:"):
                try:
                    remaining = int(response.split(":", 1)[1])
                except ValueError:
                    remaining = 0
                self._logger.log(
                    f"Pairing request accepted (OTP valid {remaining}s)", Logger.INFO
                )
                return True, remaining, None

            if response.startswith(f"{RESP_ERROR}:"):
                code = response.split(":", 1)[1]
                self._logger.warning("Pairing request rejected", code=code)
                return False, 0, code

            self._logger.log(
                f"Unexpected response to pairing request: {response!r}",
                Logger.WARNING,
            )
            return False, 0, "UNEXPECTED_RESPONSE"

        except asyncio.TimeoutError:
            self._logger.log("Pairing request timeout", Logger.WARNING)
            return False, 0, "TIMEOUT"
        except ConnectionRefusedError:
            self._logger.log(
                f"Pairing request refused by {self._server_host}:{self._server_port}",
                Logger.WARNING,
            )
            return False, 0, "CONNECTION_REFUSED"
        except Exception as e:
            self._logger.error("Pairing request failed", error=str(e))
            return False, 0, "ERROR"

    async def pair_with_server(
        self,
        identity: DeviceIdentity,
        trust: TrustStore,
        otp: str,
        hostname: str = "",
        server_name: str = "",
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Pair with the server using the OTP shown on its screen.

        Args:
            identity: This device's identity, sent to the server
            trust: Store where the server is pinned
            otp: One-time password read on the server
            hostname: This device's name, shown on the server
            server_name: Label stored with the pinned server

        Returns:
            Tuple of (server_device_id, error_code). Exactly one is None.
        """
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self._server_host, self._server_port),
                timeout=self._timeout,
            )
        except asyncio.TimeoutError:
            self._logger.warning("Pairing connection timeout")
            return None, "TIMEOUT"
        except ConnectionRefusedError:
            self._logger.warning(
                "Pairing connection refused",
                host=self._server_host,
                port=self._server_port,
            )
            return None, "CONNECTION_REFUSED"
        except OSError as e:
            self._logger.error("Pairing connection failed", error=str(e))
            return None, "ERROR"

        try:
            self._remember_peer(writer)
            request = f"{REQ_PAIR_DEVICE}\n"
            if hostname:
                request += f"{HDR_HOSTNAME}:{hostname}\n"
            writer.write((request + "\n").encode("utf-8"))

            sid = await _read_reply(reader)
            scalar, ya = _ephemeral(otp, sid)
            await _write_frame(writer, ya)
            yb = await _read_reply(reader)
            if len(yb) != cpace.FIELD_BYTES:
                raise ValueError("invalid server share")
            session = _PairingSession(sid, cpace.scalar_mult(scalar, yb), ya, yb)
            await _write_frame(
                writer,
                session.tag(ya, _AD_CLIENT)
                + session.seal(identity.cert_pem, _CLIENT_CERT_LABEL),
            )

            reply = await _read_reply(reader)
            tag, sealed = reply[:_TAG_BYTES], reply[_TAG_BYTES:]
            if not hmac.compare_digest(tag, session.tag(yb, _AD_SERVER)):
                self._logger.warning("Server did not prove the OTP")
                return None, ERR_SERVER_NOT_VERIFIED
            server_pem = session.open(sealed, _SERVER_CERT_LABEL)
        except PairingRefused as e:
            self._logger.warning("Pairing rejected by server", code=e.code)
            return None, e.code
        except (
            asyncio.IncompleteReadError,
            asyncio.TimeoutError,
            ConnectionError,
            ValueError,
            InvalidTag,
            cpace.CPaceAbort,
        ) as e:
            self._logger.warning("Pairing failed", error=repr(e))
            return None, ERR_PROTOCOL
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

        try:
            device_id = trust.add(server_pem, server_name, ROLE_SERVER)
        except ValueError as e:
            self._logger.error("Cannot pin server certificate", error=str(e))
            return None, ERR_PAIRING_FAILED
        self._logger.info("Paired with server", device_id=device_id)
        return device_id, None

    def _remember_peer(self, writer: asyncio.StreamWriter) -> None:
        sock = writer.get_extra_info("socket")
        if sock is None:
            return
        try:
            self._resolved_host = sock.getpeername()[0]
        except OSError as e:
            # A half-closed socket can fail here: the host stays unknown.
            self._logger.debug("getpeername failed during pairing", error=str(e))
