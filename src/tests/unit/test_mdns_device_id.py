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

"""The device id is the mDNS instance name: it must fit a DNS label."""

from unittest.mock import AsyncMock

import pytest
from zeroconf import DNSOutgoing
from zeroconf.const import _FLAGS_AA, _FLAGS_QR_RESPONSE

from service import ServiceDiscovery
from utils.crypto.identity import DeviceIdentity


async def _advertised(uid):
    """Register with a fake responder and encode what would go on the wire."""
    zeroconf = AsyncMock()
    discovery = ServiceDiscovery(async_mdns=zeroconf)
    await discovery.register_service("192.168.1.82", 55655, uid=uid)
    info = zeroconf.async_register_service.call_args[0][0]
    out = DNSOutgoing(_FLAGS_QR_RESPONSE | _FLAGS_AA)
    for record in (
        info.dns_pointer(),
        info.dns_service(),
        info.dns_text(),
        *info.dns_addresses(),
    ):
        out.add_answer_at_time(record, 0)
    return info, out.packets()


async def test_a_device_id_is_a_valid_instance_name(tmp_path):
    identity = DeviceIdentity(tmp_path)
    identity.ensure()
    info, packets = await _advertised(identity.device_id)
    assert info.name.startswith(f"{identity.device_id}.")
    assert packets


async def test_the_dns_label_limit_is_63():
    """Control: proves the checks above really look at the label length."""
    assert (await _advertised("A" * 63))[1]
    with pytest.raises(ValueError, match="Invalid service type or name"):
        await _advertised("A" * 64)
