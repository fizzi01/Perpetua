"""
Unit tests for the config package.
Tests ApplicationConfig, ServerConfig, and ClientConfig classes.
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
import json
import msgspec.json
import os
import sys

import pytest

from config import ApplicationConfig, ServerConfig, ClientConfig, ServerInfo
from model.client import ClientObj

_encoder = msgspec.json.Encoder()
_decoder = msgspec.json.Decoder()


# ============================================================================
# Test ApplicationConfig
# ============================================================================


class TestApplicationConfig:
    """Test ApplicationConfig class."""

    def test_application_config_initialization(self):
        """Test that ApplicationConfig initializes with default values."""
        config = ApplicationConfig()

        assert config.service_name == "Perpetua"
        assert config.app_name == "Perpetua"
        assert config.main_path != ""
        assert config.ssl_path == "ssl/"
        assert config.config_path == "config/"
        assert config.max_chunk_size == 1024
        assert config.max_delay_tolerance == 0.1

    def test_set_save_path_creates_directory(self, temp_dir):
        """Test that set_save_path creates directory if it doesn't exist."""
        config = ApplicationConfig()
        new_path = os.path.join(str(temp_dir), "new_config_dir")

        assert not os.path.exists(new_path)

        config.set_save_path(new_path)

        assert os.path.exists(new_path)
        assert config.main_path == new_path

    def test_set_save_path_with_existing_directory(self, temp_dir):
        """Test that set_save_path works with existing directory."""
        config = ApplicationConfig()

        config.set_save_path(str(temp_dir))

        assert config.main_path == str(temp_dir)

    def test_get_save_path(self, temp_dir):
        """Test get_save_path returns correct path."""
        config = ApplicationConfig()
        config.set_save_path(str(temp_dir))

        assert config.get_save_path() == str(temp_dir)

    def test_get_config_dir(self, temp_dir):
        """Test get_config_dir returns correct path."""
        config = ApplicationConfig()
        config.set_save_path(str(temp_dir))

        expected_path = os.path.join(str(temp_dir), "config/")
        assert config.get_config_dir() == expected_path

    def test_get_certificate_path(self, temp_dir):
        """Test get_certificate_path returns correct path."""
        config = ApplicationConfig()
        config.set_save_path(str(temp_dir))

        expected_path = os.path.join(str(temp_dir), "config/", "ssl/")
        assert config.get_certificate_path() == expected_path


# ============================================================================
# Test ServerConfig - Initialization and Basic Operations
# ============================================================================


class TestServerConfigInitialization:
    """Test ServerConfig initialization."""

    def test_server_config_with_app_config(self, app_config):
        """Test ServerConfig with custom ApplicationConfig."""
        server_config = ServerConfig(app_config)

        assert server_config.app_config == app_config


# ============================================================================
# Test ServerConfig - Connection Management
# ============================================================================


class TestServerConfigConnection:
    """Test ServerConfig connection management."""

    def test_set_connection_params(self, server_config):
        """Test setting connection parameters."""
        server_config.set_connection_params(
            host="192.168.1.1", port=8080, heartbeat_interval=5
        )

        assert server_config.host == "192.168.1.1"
        assert server_config.port == 8080
        assert server_config.heartbeat_interval == 5


# ============================================================================
# Test ServerConfig - Stream Management
# ============================================================================


class TestServerConfigStreams:
    """Test ServerConfig stream management."""

    def test_enable_and_disable_stream(self, server_config):
        """Test enabling and disabling streams."""
        server_config.enable_stream(0)
        assert server_config.is_stream_enabled(0) is True

        server_config.disable_stream(0)
        assert server_config.is_stream_enabled(0) is False

    def test_stream_not_enabled_by_default(self, server_config):
        """Test that streams are not enabled by default."""
        assert server_config.is_stream_enabled(999) is False


# ============================================================================
# Test ServerConfig - SSL Management
# ============================================================================


class TestServerConfigSSL:
    """Test ServerConfig SSL management."""

    def test_enable_and_disable_ssl(self, server_config):
        """Test enabling and disabling SSL."""
        server_config.enable_ssl()
        assert server_config.ssl_enabled is True

        server_config.disable_ssl()
        assert server_config.ssl_enabled is False


# ============================================================================
# Test ServerConfig - Client Management
# ============================================================================


class TestServerConfigClientManagement:
    """Test ServerConfig client management."""

    def test_add_get_and_remove_by_uid(self, server_config):
        client = server_config.add_client(
            ClientObj(uid="A", ip_addresses="192.168.1.100", hostname="test-client")
        )
        assert server_config.get_client(uid="A") is client
        server_config.remove_client(client)
        assert server_config.get_clients() == []

    def test_unknown_uid_is_not_found(self, server_config):
        assert server_config.get_client(uid="missing") is None


# ============================================================================
# Test ServerConfig - Serialization
# ============================================================================


def test_server_uid_is_no_longer_a_setting():
    """Old files still carry it: it is read without error and not written back."""
    info = ServerInfo.from_dict({"uid": "OLD", "host": "10.0.0.9", "port": 55655})
    assert info.host == "10.0.0.9"
    assert "uid" not in info.to_dict()


class TestServerConfigSerialization:
    """Test ServerConfig serialization."""

    def test_to_dict_roundtrip(self, server_config):
        """Test to_dict and from_dict roundtrip."""
        server_config.set_connection_params(host="127.0.0.1", port=8080)
        server_config.enable_stream(0)
        server_config.enable_ssl()

        # Convert to dict
        data = server_config.to_dict()

        # Load into new config
        new_config = ServerConfig()
        new_config.from_dict(data)

        # Verify
        assert new_config.host == "127.0.0.1"
        assert new_config.port == 8080
        assert new_config.is_stream_enabled(0) is True
        assert new_config.ssl_enabled is True

    def test_from_dict_with_string_stream_keys(self, server_config):
        """Test that string keys in streams_enabled are converted to int."""
        data = {"streams_enabled": {"0": True, "1": True, "12": False}}

        server_config.from_dict(data)

        assert server_config.is_stream_enabled(0) is True
        assert server_config.is_stream_enabled(1) is True
        assert server_config.is_stream_enabled(12) is False

    def test_to_dict_carries_fields_the_daemon_hand_builds(self, server_config):
        """A field absent there is a field the GUI cannot read back."""
        data = server_config.to_dict()

        assert "host" in data
        assert "pairing_port" not in data  # pairing rides the data port

    def test_an_old_pairing_port_is_ignored(self, server_config):
        server_config.from_dict({"port": 55655, "pairing_port": 55653})
        assert server_config.port == 55655
        assert "pairing_port" not in server_config.to_dict()


class TestServerConfigAdvertise:
    """``host`` is the bind address; the advertisement is derived from it."""

    def test_host_defaults_to_all_interfaces(self, server_config):
        assert server_config.host == "0.0.0.0"

    @pytest.mark.parametrize("bogus", [123, [], {}, "", "   ", None])
    def test_an_unusable_host_falls_back_to_the_wildcard(self, server_config, bogus):
        """A botched manual edit must leave a server that still starts, not
        one that cannot bind anything."""
        server_config.from_dict({"host": bogus})

        assert server_config.host == "0.0.0.0"

    def test_host_roundtrip(self, server_config):
        server_config.host = "10.0.0.1"

        reloaded = ServerConfig()
        reloaded.from_dict(server_config.to_dict())

        assert reloaded.host == "10.0.0.1"

    def test_a_bound_address_advertises_only_itself(self, server_config):
        """Anything else would point clients at an address the socket is not
        listening on."""
        server_config.host = "10.0.0.1"

        assert server_config.get_advertise_addresses([]) == ["10.0.0.1"]

    def test_legacy_wildcard_host_means_every_interface(self, server_config):
        """No migration step: the value 1.6.0 already stored reads correctly."""
        from utils.net._base import LocalInterface

        ifaces = [
            LocalInterface("en0", "Wi-Fi", "192.168.1.20", 24, "192.168.1.0/24", True),
            LocalInterface("eth1", "Ethernet", "10.0.0.1", 24, "10.0.0.0/24", False),
        ]
        server_config.from_dict({"host": "0.0.0.0"})

        assert server_config.get_advertise_addresses(ifaces) == [
            "192.168.1.20",
            "10.0.0.1",
        ]

    def test_legacy_concrete_host_selects_that_interface(self, server_config):
        """The value the GUI bug used to persist now reads as an explicit pick."""
        from utils.net._base import LocalInterface

        ifaces = [
            LocalInterface("en0", "Wi-Fi", "192.168.1.20", 24, "192.168.1.0/24", True),
            LocalInterface("eth1", "Ethernet", "10.0.0.1", 24, "10.0.0.0/24", False),
        ]
        server_config.from_dict({"host": "10.0.0.1"})

        assert server_config.get_advertise_addresses(ifaces)[0] == "10.0.0.1"


# ============================================================================
# Test ServerConfig - Persistence
# ============================================================================


@pytest.mark.anyio
class TestServerConfigPersistence:
    """Test ServerConfig persistence (save/load)."""

    async def test_save_and_load_roundtrip(self, server_config, temp_dir):
        """Test saving and loading preserves data."""
        config_file = os.path.join(str(temp_dir), "roundtrip.json")

        # Configure
        server_config.set_connection_params(host="10.0.0.1", port=7777)
        server_config.enable_stream(0)
        server_config.enable_ssl()

        # Save
        await server_config.save(config_file)
        assert os.path.exists(config_file)

        # Load into new config
        new_config = ServerConfig()
        loaded = await new_config.load(config_file)
        assert loaded is True

        # Verify
        assert new_config.host == "10.0.0.1"
        assert new_config.port == 7777
        assert new_config.is_stream_enabled(0) is True
        assert new_config.ssl_enabled is True

    async def test_load_non_existent_file(self, server_config, temp_dir):
        """Test loading from non-existent file returns False."""
        config_file = os.path.join(str(temp_dir), "non_existent.json")
        loaded = await server_config.load(config_file)
        assert loaded is False

    def test_sync_load(self, app_config_with_test_files, server_config_with_test_files):
        """Test synchronous loading from file."""
        loaded = server_config_with_test_files.sync_load()
        assert loaded is True


# ============================================================================
# Test config cache invalidation + LRU
# ============================================================================


@pytest.mark.anyio
class TestConfigCacheInvalidation:
    """Cache invalidation on save() and LRU eviction."""

    async def test_save_invalidates_cache(self, server_config, temp_dir):
        """After save() the cached parse for the same file is dropped."""
        from config.store import _config_cache

        config_file = os.path.join(str(temp_dir), "cache_inval.json")
        server_config.set_connection_params(host="1.2.3.4", port=4242)
        await server_config.save(config_file)

        # Prime the cache by loading once.
        new_config = ServerConfig()
        await new_config.load(config_file)
        assert config_file in _config_cache

        # Save again; the entry must be evicted regardless of mtime granularity.
        server_config.set_connection_params(host="5.6.7.8", port=5252)
        await server_config.save(config_file)
        assert config_file not in _config_cache

    async def test_save_then_load_sees_fresh_state(self, server_config, temp_dir):
        """Concurrent load after save returns the value written, not the cached one."""
        config_file = os.path.join(str(temp_dir), "fresh.json")

        server_config.set_connection_params(host="10.0.0.1", port=1111)
        await server_config.save(config_file)

        first = ServerConfig()
        await first.load(config_file)
        assert first.host == "10.0.0.1"
        assert first.port == 1111

        # Overwrite without changing mtime granularity (fast successive save).
        server_config.set_connection_params(host="10.0.0.2", port=2222)
        await server_config.save(config_file)

        second = ServerConfig()
        await second.load(config_file)
        assert second.host == "10.0.0.2"
        assert second.port == 2222

    def test_cache_evicts_lru_when_over_capacity(self, server_config, temp_dir):
        """OrderedDict eviction kicks in once `_CONFIG_CACHE_MAX` is exceeded."""
        from config.store import (
            _CONFIG_CACHE_MAX,
            _config_cache,
            _get_cached_or_load_sync,
        )

        _config_cache.clear()

        files = []
        for i in range(_CONFIG_CACHE_MAX + 5):
            p = os.path.join(str(temp_dir), f"cfg_{i}.json")
            with open(p, "w") as f:
                json.dump({"i": i}, f)
            files.append(p)
            _get_cached_or_load_sync(p)

        assert len(_config_cache) == _CONFIG_CACHE_MAX
        # The earliest inserts have been evicted; the last MAX entries remain.
        for evicted in files[:5]:
            assert evicted not in _config_cache
        for kept in files[5:]:
            assert kept in _config_cache

    def test_cache_hit_promotes_entry(self, temp_dir):
        """Touching an entry moves it to most-recently-used end of the LRU."""
        from config.store import _config_cache, _get_cached_or_load_sync

        _config_cache.clear()

        p1 = os.path.join(str(temp_dir), "a.json")
        p2 = os.path.join(str(temp_dir), "b.json")
        for p in (p1, p2):
            with open(p, "w") as f:
                json.dump({}, f)

        _get_cached_or_load_sync(p1)
        _get_cached_or_load_sync(p2)
        assert list(_config_cache.keys())[-1] == p2

        # Hit p1: it should become the MRU end.
        _get_cached_or_load_sync(p1)
        assert list(_config_cache.keys())[-1] == p1


# ============================================================================
# Test ClientConfig - Hostname Management
# ============================================================================


@pytest.mark.anyio
class TestClientConfigHostname:
    """Test ClientConfig hostname management."""

    def test_set_and_get_hostname(self, client_config):
        """Test setting and getting client hostname."""
        client_config.set_hostname("test-hostname")
        assert client_config.get_hostname() == "test-hostname"


# ============================================================================
# Test ClientConfig - Stream Management
# ============================================================================


@pytest.mark.anyio
class TestClientConfigStreams:
    """Test ClientConfig stream management."""

    def test_enable_and_disable_stream(self, client_config):
        """Test enabling and disabling streams."""
        client_config.enable_stream(1)
        assert client_config.is_stream_enabled(1) is True

        client_config.disable_stream(1)
        assert client_config.is_stream_enabled(1) is False


# ============================================================================
# Test ClientConfig - Server Connection Management
# ============================================================================


@pytest.mark.anyio
class TestClientConfigServerConnection:
    """Test ClientConfig server connection management."""

    def test_set_server_connection(self, client_config):
        """Test setting server connection parameters."""
        client_config.set_server_connection(
            host="10.0.0.1",
            port=8080,
            heartbeat_interval=5,
            auto_reconnect=False,
        )

        assert client_config.get_server_host() == "10.0.0.1"
        assert client_config.get_server_port() == 8080
        assert client_config.get_heartbeat_interval() == 5
        assert client_config.do_auto_reconnect() is False


# ============================================================================
# Test ClientConfig - SSL Management
# ============================================================================


@pytest.mark.anyio
class TestClientConfigSSL:
    """Test ClientConfig SSL management."""

    def test_enable_and_disable_ssl(self, client_config):
        """Test enabling and disabling SSL."""
        client_config.enable_ssl()
        assert client_config.ssl_enabled is True
        assert client_config.server_info.ssl is True

        client_config.disable_ssl()
        assert client_config.ssl_enabled is False
        assert client_config.server_info.ssl is False


# ============================================================================
# Test ClientConfig - ServerInfo Serialization
# ============================================================================


@pytest.mark.anyio
class TestServerInfoSerialization:
    """Test ServerInfo serialization."""

    def test_server_info_roundtrip(self):
        """Test ServerInfo to_dict and from_dict roundtrip."""
        server_info = ServerInfo(
            host="10.0.0.1",
            port=8080,
            heartbeat_interval=5,
            auto_reconnect=False,
        )

        data = server_info.to_dict()
        new_info = ServerInfo.from_dict(data)

        assert new_info.host == "10.0.0.1"
        assert new_info.port == 8080
        assert new_info.heartbeat_interval == 5
        assert new_info.auto_reconnect is False

    def test_from_dict_defaults_ssl_to_true(self):
        """Encryption is forced: a server_info block missing 'ssl' loads as True.

        A missing key must never silently downgrade to an insecure connection;
        this matches ClientConfig.ssl_enabled and ServerInfo.__init__ defaults.
        """
        info = ServerInfo.from_dict({"host": "10.0.0.1", "port": 8080})

        assert info.ssl is True


# ============================================================================
# Test ClientConfig - Serialization
# ============================================================================


@pytest.mark.anyio
class TestClientConfigSerialization:
    """Test ClientConfig serialization."""

    def test_to_dict_and_from_dict(self, client_config):
        """Test to_dict and from_dict roundtrip."""
        client_config.set_hostname("test-client")
        client_config.set_server_connection(host="10.0.0.1", port=8080)
        client_config.enable_stream(1)

        # Convert to dict
        data = client_config.to_dict()

        # Load into new config
        new_config = ClientConfig()
        new_config.from_dict(data)

        # Verify
        assert new_config.get_hostname() == "test-client"
        assert new_config.get_server_host() == "10.0.0.1"
        assert new_config.get_server_port() == 8080
        assert new_config.is_stream_enabled(1) is True

    def test_from_dict_with_string_stream_keys(self, client_config):
        """Test that string keys in streams_enabled are converted to int."""
        data = {"streams_enabled": {"1": True, "4": True, "12": False}}

        client_config.from_dict(data)

        assert client_config.is_stream_enabled(1) is True
        assert client_config.is_stream_enabled(4) is True
        assert client_config.is_stream_enabled(12) is False

    def test_uid_not_serialized(self, client_config):
        """The client UID lives only in the certificate, never in config.json."""
        client_config.set_uid("in-memory-uid")

        data = client_config.to_dict()

        assert "uid" not in data

    def test_from_dict_ignores_stray_uid(self, client_config):
        """A stray 'uid' in an existing file is ignored (not read back)."""
        data = {"uid": "leftover-uid", "client_hostname": "test-client"}

        client_config.from_dict(data)

        assert client_config.get_uid() is None
        assert client_config.get_hostname() == "test-client"


# ============================================================================
# Test ClientConfig - Persistence
# ============================================================================


@pytest.mark.anyio
class TestClientConfigPersistence:
    """Test ClientConfig persistence (save/load)."""

    async def test_save_and_load_roundtrip(self, client_config, temp_dir):
        """Test saving and loading preserves data."""
        config_file = os.path.join(str(temp_dir), "roundtrip.json")

        # Configure
        client_config.set_hostname("roundtrip-client")
        client_config.set_server_connection(host="10.0.0.1", port=8080)
        client_config.enable_stream(1)

        # Save
        await client_config.save(config_file)
        assert os.path.exists(config_file)

        # Load into new config
        new_config = ClientConfig()
        loaded = await new_config.load(config_file)
        assert loaded is True

        # Verify
        assert new_config.get_hostname() == "roundtrip-client"
        assert new_config.get_server_host() == "10.0.0.1"
        assert new_config.get_server_port() == 8080
        assert new_config.is_stream_enabled(1) is True

    async def test_uid_never_written_to_file(self, client_config, temp_dir):
        """A save/load round-trip must never write 'uid' to the JSON file."""
        config_file = os.path.join(str(temp_dir), "no_uid.json")

        client_config.set_hostname("roundtrip-client")
        client_config.set_uid("in-memory-uid")

        await client_config.save(config_file)

        with open(config_file, "r") as f:
            saved = json.load(f)
        # The client section must carry no top-level 'uid' (the nested
        # server_info block legitimately keeps the *server* uid).
        assert "uid" not in saved[client_config.app_config.client_key]

        new_config = ClientConfig()
        await new_config.load(config_file)
        assert new_config.get_uid() is None

    async def test_load_non_existent_file(self, client_config, temp_dir):
        """Test loading from non-existent file returns False."""
        config_file = os.path.join(str(temp_dir), "non_existent.json")
        loaded = await client_config.load(config_file)
        assert loaded is False

    def test_sync_load(self, app_config_with_test_files, client_config_with_test_files):
        """Test synchronous loading from file."""
        loaded = client_config_with_test_files.sync_load()
        assert loaded is True


class TestRuntimePathsAreInstanceScoped:
    """Runtime files must follow the config's own save path.

    ``get_state_path``/``get_default_log_file`` used to be classmethods that
    always resolved to the production location. The test suite therefore
    appended to the user's real daemon.log *and* overwrote the real
    ``daemon.endpoint`` with a test socket - which pointed a live GUI at a
    socket that kept appearing and vanishing, so it flapped while the real
    daemon stayed up and responsive.
    """

    def test_state_path_follows_the_configured_save_path(self, temp_dir):
        cfg = ApplicationConfig(auto_init=False)
        cfg.set_save_path(str(temp_dir))

        assert cfg.get_state_path() == str(temp_dir)

    def test_log_file_lands_under_the_configured_save_path(self, temp_dir):
        cfg = ApplicationConfig(auto_init=False)
        cfg.set_save_path(str(temp_dir))

        log_file = cfg.get_default_log_file()

        assert log_file is not None
        assert log_file.startswith(str(temp_dir))

    def test_two_configs_do_not_share_runtime_paths(self, tmp_path):
        a = ApplicationConfig(auto_init=False)
        a.set_save_path(str(tmp_path / "a"))
        b = ApplicationConfig(auto_init=False)
        b.set_save_path(str(tmp_path / "b"))

        assert a.get_state_path() != b.get_state_path()
        assert a.get_default_log_file() != b.get_default_log_file()

    def test_unconfigured_config_still_uses_the_default_location(self):
        """The real daemon keeps its existing layout."""
        cfg = ApplicationConfig(auto_init=False)

        assert cfg.get_state_path() == ApplicationConfig.get_default_state_path()

    def test_log_file_is_none_when_file_logging_is_off(self, temp_dir, monkeypatch):
        monkeypatch.setattr(ApplicationConfig, "DEFAULT_LOG_FILE", None)
        cfg = ApplicationConfig(auto_init=False)
        cfg.set_save_path(str(temp_dir))

        assert cfg.get_default_log_file() is None


# ============================================================================
# Test the shared config file: every section goes through one write path
# ============================================================================


@pytest.mark.anyio
class TestSharedConfigFileWrites:
    """The server, client and general sections live in one file."""

    async def test_concurrent_section_saves_keep_every_section(
        self, app_config, temp_dir
    ):
        config_file = os.path.join(str(temp_dir), "shared.json")
        server = ServerConfig(app_config, config_file)
        client = ClientConfig(app_config, config_file)

        for i in range(20):
            server.set_connection_params(port=10000 + i)
            client.set_hostname(f"client-{i}")

            await asyncio.gather(server.save(), client.save())

            with open(config_file) as f:
                saved = json.load(f)
            assert saved[app_config.server_key]["port"] == 10000 + i
            assert saved[app_config.client_key]["client_hostname"] == f"client-{i}"

    async def test_concurrent_saves_leave_no_temp_files(self, app_config, temp_dir):
        config_dir = temp_dir / "cfg"
        config_file = str(config_dir / "config.json")
        configs = [ServerConfig(app_config, config_file) for _ in range(4)]

        await asyncio.gather(*(c.save() for c in configs))

        assert os.listdir(config_dir) == ["config.json"]

    async def test_unreadable_file_is_backed_up_before_save(
        self, server_config, temp_dir
    ):
        config_dir = temp_dir / "cfg"
        config_dir.mkdir()
        config_file = config_dir / "config.json"
        original = b'{"client": {"client_hostname": "kept"'
        config_file.write_bytes(original)

        await server_config.save(str(config_file))

        backups = [
            p for p in config_dir.iterdir() if p.name.startswith("config.json.corrupt-")
        ]
        assert len(backups) == 1
        assert backups[0].read_bytes() == original
        saved = json.loads(config_file.read_text())
        assert server_config.app_config.server_key in saved

    @pytest.mark.skipif(
        sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
        reason="POSIX permissions, not enforced for root",
    )
    async def test_save_refuses_a_file_it_cannot_read(self, server_config, temp_dir):
        config_file = temp_dir / "config.json"
        original = b'{"client": {"client_hostname": "kept"}}'
        config_file.write_bytes(original)
        config_file.chmod(0)
        try:
            with pytest.raises(IOError):
                await server_config.save(str(config_file))
        finally:
            config_file.chmod(0o600)

        assert config_file.read_bytes() == original

    def test_init_config_file_never_leaves_a_partial_file(self, temp_dir, monkeypatch):
        cfg = ApplicationConfig(auto_init=False)
        cfg.set_save_path(str(temp_dir))

        def crash_before_rename(_src, _dst):
            raise OSError("simulated crash before rename")

        monkeypatch.setattr(os, "replace", crash_before_rename)

        assert cfg.init_config_file() is False
        config_dir = cfg.get_config_dir()
        assert not os.path.isdir(config_dir) or os.listdir(config_dir) == []


# ============================================================================
# Test the obsolete ``general`` section: written by earlier versions, never read
# ============================================================================


@pytest.mark.anyio
class TestObsoleteGeneralSection:
    async def test_save_drops_the_general_section(self, server_config, temp_dir):
        config_file = temp_dir / "config.json"
        config_file.write_text(
            json.dumps(
                {
                    "general": {"default_port": 1234},
                    "client": {"client_hostname": "kept"},
                }
            )
        )

        await server_config.save(str(config_file))

        saved = json.loads(config_file.read_text())
        assert "general" not in saved
        assert saved["client"] == {"client_hostname": "kept"}
        assert server_config.app_config.server_key in saved

    def test_new_config_has_only_server_and_client(self, temp_dir):
        cfg = ApplicationConfig(auto_init=False)
        cfg.set_save_path(str(temp_dir))

        assert cfg.init_config_file() is True

        config_file = os.path.join(cfg.get_config_dir(), cfg.config_file)
        with open(config_file) as f:
            saved = json.load(f)
        assert sorted(saved) == sorted([cfg.server_key, cfg.client_key])
