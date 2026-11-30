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

"""A portal backend that plays the user, behind the real xdg-desktop-portal.

Implements ``org.freedesktop.impl.portal.RemoteDesktop`` (version 2) the way a
desktop backend does: a ``Start`` without valid ``restore_data`` is a "dialog"
answered according to the configured behaviour, one with valid data is a
silent restore. ``ConnectToEIS`` hands out a client fd of a real libeis server
that offers a relative and an absolute pointer and records what it receives.

With ``--mutter`` (level 2) it is what xdg-desktop-portal-gnome is minus the
dialogs: RemoteDesktop and InputCapture are forwarded to a running
gnome-shell's ``org.gnome.Mutter.*`` sessions, so the EIS fds, the barriers
and the cursor are the compositor's own.

The test drives and inspects it through ``org.perpetua.Test`` on the same
object. Runs on the system Python (dbus-python, GLib, snegg).

    python3 fake_portal.py [--rd-version N] [--mutter]
"""

import argparse
import json
import os
import socket
import sys
import uuid

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

BUS_NAME = "org.freedesktop.impl.portal.PerpetuaTest"
MAIN_OBJ = "/org/freedesktop/portal/desktop"
RD_IFACE = "org.freedesktop.impl.portal.RemoteDesktop"
IC_IFACE = "org.freedesktop.impl.portal.InputCapture"
MUTTER = "org.gnome.Mutter"
REQUEST_IFACE = "org.freedesktop.impl.portal.Request"
SESSION_IFACE = "org.freedesktop.impl.portal.Session"
TEST_IFACE = "org.perpetua.Test"
VENDOR = "PerpetuaTest"

POINTER = 2  # AvailableDeviceTypes bit for a pointer
REGION = (0, 0, 1920, 1080)  # x, y, w, h of the absolute device

APPROVE, DENY, IGNORE = "approve", "deny", "ignore"


class Request(dbus.service.Object):
    """An impl Request: closing it while a "dialog" waits answers it as cancelled."""

    def __init__(self, bus, path, on_close=None):
        super().__init__(bus, path)
        self.on_close = on_close

    @dbus.service.method(REQUEST_IFACE)
    def Close(self):
        if self.on_close is not None:
            self.on_close()
        self.remove_from_connection()


class Session(dbus.service.Object):
    def __init__(self, backend, bus, path, app_id):
        super().__init__(bus, path)
        self.backend = backend
        self.path = path
        self.app_id = app_id
        self.restore_data = None
        self.persist_mode = 0
        # --mutter: the compositor session this portal session forwards to.
        self.mutter = None
        self.barrier_ids: dict[int, int] = {}  # mutter id -> portal id

    @dbus.service.method(SESSION_IFACE)
    def Close(self):
        self.backend.stats["sessions_closed"] += 1
        self.backend.sessions.pop(self.path, None)
        if self.mutter is not None:
            try:
                self.mutter.Close() if self.backend.is_ic(self) else self.mutter.Stop()
            except dbus.exceptions.DBusException:
                pass
        self.remove_from_connection()

    @dbus.service.signal(SESSION_IFACE, signature="a{sv}")
    def Closed(self, details):
        pass


class Eis:
    """A libeis server; each ConnectToEIS adds one client to it."""

    def __init__(self, record):
        from snegg import eis
        from snegg.c.libeis import libeis

        self._eis = eis
        self._libeis = libeis
        self.ctx = eis.Eis.create_for_fd(None)
        self.record = record
        GLib.io_add_watch(self.ctx.fd, GLib.IO_IN, self._dispatch)

    def add_client(self) -> int:
        # snegg's add_client_fd passes the wrong arguments; the C call
        # returns the new client fd itself.
        fd = self._libeis.backend_fd_add_client(self.ctx._cobject)
        if fd < 0:
            raise OSError(-fd, "eis_backend_fd_add_client failed")
        return fd

    def _dispatch(self, *_):
        eis = self._eis
        self.ctx.dispatch()
        known = {t.value for t in eis.EventType}
        for event in self.ctx.events:
            # libeis knows event types snegg's enum does not (e.g. 91).
            raw = self._libeis.event_get_type(event._cobject)
            if raw not in known:
                continue
            etype = eis.EventType(raw)
            if etype == eis.EventType.CLIENT_CONNECT:
                client = event.client
                client.connect()
                seat = client.new_seat("perpetua-test-seat")
                seat.configure_capabilities(
                    [
                        eis.DeviceCapability.POINTER,
                        eis.DeviceCapability.POINTER_ABSOLUTE,
                        eis.DeviceCapability.BUTTON,
                        eis.DeviceCapability.SCROLL,
                    ]
                )
                seat.add()
            elif etype == eis.EventType.SEAT_BIND:
                self._add_devices(event.seat)
            elif etype == eis.EventType.POINTER_MOTION:
                e = event.pointer_event
                self.record("motion", dx=e.dx, dy=e.dy)
            elif etype == eis.EventType.POINTER_MOTION_ABSOLUTE:
                e = event.pointer_absolute_event
                self.record("absolute", x=e.x, y=e.y)
            elif etype == eis.EventType.BUTTON_BUTTON:
                e = event.button_event
                self.record("button", button=e.button, pressed=e.is_press)
            elif etype == eis.EventType.CLIENT_DISCONNECT:
                self.record("disconnect")
                event.client.disconnect()
        return True

    def _add_devices(self, seat):
        eis = self._eis
        rel = seat.new_device()
        rel.configure(
            name="perpetua-test-pointer",
            capabilities=[
                eis.DeviceCapability.POINTER,
                eis.DeviceCapability.BUTTON,
                eis.DeviceCapability.SCROLL,
            ],
        )
        rel.add()
        rel.resume()
        x, y, w, h = REGION
        absolute = seat.new_device()
        absolute.configure(
            name="perpetua-test-absolute",
            capabilities=[
                eis.DeviceCapability.POINTER_ABSOLUTE,
                eis.DeviceCapability.BUTTON,
                eis.DeviceCapability.SCROLL,
            ],
            regions=[
                eis.ConfigureRegion(offset=(x, y), size=(w, h), physical_scale=1.0)
            ],
        )
        absolute.add()
        absolute.resume()
        # Keep the wrappers alive for as long as the server runs.
        self.devices = getattr(self, "devices", []) + [rel, absolute]


class InputCapture(dbus.service.Object):
    """impl InputCapture, forwarded to Mutter (--mutter only).

    A base class of ``Backend`` because RemoteDesktop has members of the same
    name: dbus-python looks a method up by attribute name along the MRO and
    skips one annotated for another interface.
    """

    @dbus.service.method(
        IC_IFACE,
        in_signature="oossa{sv}",
        out_signature="ua{sv}",
        async_callbacks=("reply", "error"),
    )
    def CreateSession(
        self, handle, session_handle, app_id, parent_window, options, reply, error
    ):
        session = Session(self, self.bus, session_handle, str(app_id))
        self.sessions[str(session_handle)] = session
        self.ic_sessions.add(str(session_handle))
        self.stats["app_ids"].append(str(app_id))
        # InputCapture v1 has no persistence: every session is a dialog.
        self.stats["ic_dialogs"] += 1
        if self.behavior == DENY:
            return reply(dbus.UInt32(1), {})
        if self.behavior == IGNORE:
            Request(self.bus, handle, on_close=lambda: reply(dbus.UInt32(2), {}))
            return None
        ic = dbus.Interface(
            self.bus.get_object(
                MUTTER + ".InputCapture", "/org/gnome/Mutter/InputCapture"
            ),
            MUTTER + ".InputCapture",
        )
        caps = int(options.get("capabilities", POINTER))
        path = ic.CreateSession(dbus.UInt32(caps))
        obj = self.bus.get_object(MUTTER + ".InputCapture", path)
        session.mutter = dbus.Interface(obj, MUTTER + ".InputCapture.Session")
        sh = str(session_handle)
        obj.connect_to_signal(
            "Activated",
            lambda bid, aid, pos: self._on_activated(sh, bid, aid, pos),
            dbus_interface=MUTTER + ".InputCapture.Session",
        )
        obj.connect_to_signal(
            "Deactivated",
            lambda aid: self.Deactivated(sh, {"activation_id": dbus.UInt32(aid)}),
            dbus_interface=MUTTER + ".InputCapture.Session",
        )
        obj.connect_to_signal(
            "Disabled",
            lambda: self.Disabled(sh, {}),
            dbus_interface=MUTTER + ".InputCapture.Session",
        )
        obj.connect_to_signal(
            "ZonesChanged",
            lambda: self.ZonesChanged(sh, {}),
            dbus_interface=MUTTER + ".InputCapture.Session",
        )
        return reply(dbus.UInt32(0), {"capabilities": dbus.UInt32(caps & POINTER)})

    def _on_activated(self, session_handle, mutter_barrier, activation_id, pos):
        self.stats["ic_activations"] += 1
        session = self.sessions.get(session_handle)
        barrier = session.barrier_ids.get(int(mutter_barrier), 0) if session else 0
        self.Activated(
            session_handle,
            {
                "activation_id": dbus.UInt32(activation_id),
                "cursor_position": dbus.Struct(
                    (dbus.Double(pos[0]), dbus.Double(pos[1])), signature="dd"
                ),
                "barrier_id": dbus.UInt32(barrier),
            },
        )

    @dbus.service.method(IC_IFACE, in_signature="oosa{sv}", out_signature="ua{sv}")
    def GetZones(self, handle, session_handle, app_id, options):
        session = self.sessions[str(session_handle)]
        serial, zones = session.mutter.GetZones()
        return dbus.UInt32(0), {
            "zones": dbus.Array(zones, signature="(uuii)"),
            "zone_set": dbus.UInt32(serial),
        }

    @dbus.service.method(
        IC_IFACE, in_signature="oosa{sv}aa{sv}u", out_signature="ua{sv}"
    )
    def SetPointerBarriers(
        self, handle, session_handle, app_id, options, barriers, zone_set
    ):
        session = self.sessions[str(session_handle)]
        session.mutter.ClearBarriers()
        session.barrier_ids.clear()
        failed = []
        for barrier in barriers:
            bid = int(barrier["barrier_id"])
            pos = tuple(int(v) for v in barrier["position"])
            self.stats["ic_barriers"].append([bid, *pos])
            try:
                mid = session.mutter.AddBarrier(
                    dbus.UInt32(zone_set), dbus.Struct(pos, signature="iiii")
                )
                session.barrier_ids[int(mid)] = bid
            except dbus.exceptions.DBusException:
                failed.append(dbus.UInt32(bid))
        return dbus.UInt32(0), {"failed_barriers": dbus.Array(failed, signature="u")}

    @dbus.service.method(IC_IFACE, in_signature="osa{sv}", out_signature="ua{sv}")
    def Enable(self, session_handle, app_id, options):
        self.sessions[str(session_handle)].mutter.Enable()
        return dbus.UInt32(0), {}

    @dbus.service.method(IC_IFACE, in_signature="osa{sv}", out_signature="ua{sv}")
    def Disable(self, session_handle, app_id, options):
        self.sessions[str(session_handle)].mutter.Disable()
        return dbus.UInt32(0), {}

    @dbus.service.method(IC_IFACE, in_signature="osa{sv}", out_signature="ua{sv}")
    def Release(self, session_handle, app_id, options):
        self.sessions[str(session_handle)].mutter.Release(options)
        return dbus.UInt32(0), {}

    @dbus.service.method(IC_IFACE, in_signature="osa{sv}", out_signature="h")
    def ConnectToEIS(self, session_handle, app_id, options):
        return self._pass_fd(self.sessions[str(session_handle)].mutter.ConnectToEIS())

    @dbus.service.signal(IC_IFACE, signature="oa{sv}")
    def Activated(self, session_handle, options):
        pass

    @dbus.service.signal(IC_IFACE, signature="oa{sv}")
    def Deactivated(self, session_handle, options):
        pass

    @dbus.service.signal(IC_IFACE, signature="oa{sv}")
    def Disabled(self, session_handle, options):
        pass

    @dbus.service.signal(IC_IFACE, signature="oa{sv}")
    def ZonesChanged(self, session_handle, options):
        pass


class Backend(InputCapture):
    def __init__(self, bus, rd_version, mutter=False):
        super().__init__(bus, MAIN_OBJ)
        self.bus = bus
        self.rd_version = rd_version
        self.use_mutter = mutter
        self.ic_sessions: set[str] = set()
        self.behavior = APPROVE
        self.eis_fails = False
        self.sessions: dict[str, Session] = {}
        # restore id -> app id it was granted to
        self.grants: dict[str, str] = {}
        self.eis = None
        self.reset()

    def reset(self):
        self.stats = {
            "dialogs": 0,
            "restores": 0,
            "app_ids": [],
            "persist_modes": [],
            "sessions_closed": 0,
            "connect_to_eis": 0,
            "events": [],
            "ic_dialogs": 0,
            "ic_barriers": [],
            "ic_activations": 0,
        }

    def record(self, kind, **fields):
        self.stats["events"].append(dict(kind=kind, **fields))

    # -- org.freedesktop.DBus.Properties ----------------------------------

    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="ss", out_signature="v")
    def Get(self, iface, prop):
        return self.GetAll(iface)[prop]

    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        if iface == RD_IFACE:
            return {
                "version": dbus.UInt32(self.rd_version),
                "AvailableDeviceTypes": dbus.UInt32(POINTER),
            }
        if iface == IC_IFACE:
            return {
                "version": dbus.UInt32(1),
                "SupportedCapabilities": dbus.UInt32(POINTER),
            }
        return {}

    def is_ic(self, session) -> bool:
        return session.path in self.ic_sessions

    @staticmethod
    def _pass_fd(fd_obj):
        """Hand a received fd on; the reply object owns a dup."""
        fd = fd_obj.take()
        try:
            return dbus.types.UnixFd(fd)
        finally:
            os.close(fd)

    # -- org.freedesktop.impl.portal.RemoteDesktop ------------------------

    @dbus.service.method(
        RD_IFACE,
        in_signature="oosa{sv}",
        out_signature="ua{sv}",
    )
    def CreateSession(self, handle, session_handle, app_id, options):
        self.stats["app_ids"].append(str(app_id))
        self.sessions[str(session_handle)] = Session(
            self, self.bus, session_handle, str(app_id)
        )
        return dbus.UInt32(0), {"session_handle": dbus.String(session_handle)}

    @dbus.service.method(RD_IFACE, in_signature="oosa{sv}", out_signature="ua{sv}")
    def SelectDevices(self, handle, session_handle, app_id, options):
        session = self.sessions[str(session_handle)]
        session.restore_data = options.get("restore_data")
        session.persist_mode = int(options.get("persist_mode", 0))
        return dbus.UInt32(0), {}

    @dbus.service.method(
        RD_IFACE,
        in_signature="oossa{sv}",
        out_signature="ua{sv}",
        async_callbacks=("reply", "error"),
    )
    def Start(
        self, handle, session_handle, app_id, parent_window, options, reply, error
    ):
        session = self.sessions[str(session_handle)]
        self.stats["persist_modes"].append(session.persist_mode)

        restored = self._restorable(session)
        if restored:
            self.stats["restores"] += 1
            self._start_mutter_rd(session)
            return reply(dbus.UInt32(0), self._granted(session, restored))

        # No valid restore data: this is where a real backend shows its dialog.
        self.stats["dialogs"] += 1
        if self.behavior == DENY:
            return reply(dbus.UInt32(1), {})
        if self.behavior == IGNORE:
            Request(self.bus, handle, on_close=lambda: reply(dbus.UInt32(2), {}))
            return None
        self._start_mutter_rd(session)
        return reply(dbus.UInt32(0), self._granted(session, None))

    def _start_mutter_rd(self, session):
        if not self.use_mutter:
            return
        rd = dbus.Interface(
            self.bus.get_object(
                MUTTER + ".RemoteDesktop", "/org/gnome/Mutter/RemoteDesktop"
            ),
            MUTTER + ".RemoteDesktop",
        )
        path = rd.CreateSession()
        session.mutter = dbus.Interface(
            self.bus.get_object(MUTTER + ".RemoteDesktop", path),
            MUTTER + ".RemoteDesktop.Session",
        )
        session.mutter.Start()

    @dbus.service.method(RD_IFACE, in_signature="osa{sv}", out_signature="h")
    def ConnectToEIS(self, session_handle, app_id, options):
        self.stats["connect_to_eis"] += 1
        if str(session_handle) not in self.sessions:
            raise dbus.exceptions.DBusException("unknown session")
        if self.eis_fails:
            # A backend from before RemoteDesktop v2 has no ConnectToEIS.
            raise dbus.exceptions.DBusException(
                "ConnectToEIS not supported",
                name="org.freedesktop.DBus.Error.UnknownMethod",
            )
        session = self.sessions[str(session_handle)]
        if session.mutter is not None:
            return self._pass_fd(
                session.mutter.ConnectToEIS({"device-types": dbus.UInt32(POINTER)})
            )
        if self.eis is None:
            self.eis = Eis(self.record)
        fd = self.eis.add_client()
        return dbus.types.UnixFd(socket.socket(fileno=fd))

    def _restorable(self, session):
        data = session.restore_data
        if not data:
            return None
        vendor, _version, grant = data
        grant = str(grant)
        if str(vendor) == VENDOR and self.grants.get(grant) == session.app_id:
            return grant
        return None

    def _granted(self, session, previous):
        results = {"devices": dbus.UInt32(POINTER)}
        if session.persist_mode:
            # Single use, like a real backend may make it: a restore spends
            # the old data and hands out new.
            self.grants.pop(previous, None)
            grant = uuid.uuid4().hex
            self.grants[grant] = session.app_id
            results["restore_data"] = dbus.Struct(
                (VENDOR, dbus.UInt32(1), dbus.String(grant, variant_level=1)),
                signature="suv",
            )
        return results

    # -- org.perpetua.Test ------------------------------------------------

    @dbus.service.method(TEST_IFACE, in_signature="s")
    def SetBehavior(self, behavior):
        assert behavior in (APPROVE, DENY, IGNORE), behavior
        self.behavior = str(behavior)

    @dbus.service.method(TEST_IFACE, in_signature="b")
    def FailEis(self, fails):
        self.eis_fails = bool(fails)

    @dbus.service.method(TEST_IFACE)
    def Reset(self):
        self.behavior = APPROVE
        self.eis_fails = False
        self.reset()

    @dbus.service.method(TEST_IFACE)
    def RevokeAll(self):
        """The user revoked every grant from the desktop's settings."""
        self.grants.clear()

    @dbus.service.method(TEST_IFACE, out_signature="s")
    def Stats(self):
        return json.dumps(self.stats)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rd-version", type=int, default=2)
    parser.add_argument("--mutter", action="store_true")
    args = parser.parse_args()

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    backend = Backend(bus, args.rd_version, mutter=args.mutter)
    name = dbus.service.BusName(BUS_NAME, bus, do_not_queue=True)
    print("ready", flush=True)
    loop = GLib.MainLoop()
    try:
        loop.run()
    finally:
        del name, backend


if __name__ == "__main__":
    sys.exit(main())
