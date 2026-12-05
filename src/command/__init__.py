"""Handler for client/server commands arriving on the command stream."""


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

from typing import Callable, Optional

from event import (
    BusEventType,
    CommandEvent,
    EventMapper,
    ActiveScreenChangedEvent,
    ClientMonitorsUpdateCommandEvent,
    ClientMonitorsUpdatedEvent,
    ClientInputConsentCommandEvent,
    ClientInputConsentEvent,
    ClientTopologyCommandEvent,
    ClientTopologyUpdatedEvent,
    CrossScreenCommandEvent,
    ClientActiveEvent,
)
from event.bus import EventBus
from network.stream.handler import StreamHandler
from network.protocol.message import MessageType
from utils.logging import get_logger


class CommandHandler:
    """Translates command-stream messages into bus events.

    Each side accepts only the commands its peer may send (``ACCEPTED``:
    command -> handler method); anything else is dropped. ``event.source``
    is the peer the exchange read the message from, never a value the
    peer chose.
    """

    ACCEPTED: dict[str, str] = {}

    def __init__(self, event_bus: EventBus, stream: StreamHandler):
        self.event_bus = event_bus
        self.stream = stream

        self._logger = get_logger(self.__class__.__name__)

        self.stream.register_receive_callback(
            self.handle_command, message_type=MessageType.COMMAND
        )

    async def handle_command(self, message):
        try:
            event = EventMapper.get_event(message)
            if not isinstance(event, CommandEvent):
                self._logger.warning("Received non-command event", event=repr(event))
                return

            name = self.ACCEPTED.get(event.command)
            if name is None:
                self._logger.warning(
                    "Unknown command received",
                    command=event.command,
                    source=event.source,
                )
                return
            await getattr(self, name)(event)

        except Exception as e:
            self._logger.error("Command handler error", error=str(e))
            return


class ServerCommandHandler(CommandHandler):
    """Commands a client sends to the server.

    ``driven`` names the client the server is driving: only it may hand
    the cursor back, so a stale return from another can't move it.
    """

    ACCEPTED = {
        CommandEvent.CROSS_SCREEN: "handle_cross_screen",
        CommandEvent.CLIENT_MONITORS_UPDATE: "handle_client_monitors_update",
        CommandEvent.CLIENT_INPUT_CONSENT: "handle_client_input_consent",
    }

    def __init__(
        self,
        event_bus: EventBus,
        stream: StreamHandler,
        driven: Callable[[], Optional[str]],
    ):
        self._driven = driven
        super().__init__(event_bus, stream)

    async def handle_cross_screen(self, event: CommandEvent):
        """A client returns the cursor: the cursor guard stops sending to it."""
        if not event.source or event.source != self._driven():
            self._logger.debug(
                "Dropped a return from a client not driven", source=event.source
            )
            return
        crs_event = CrossScreenCommandEvent().from_command_event(event)
        await self.event_bus.dispatch(
            event_type=BusEventType.SCREEN_CHANGE_GUARD,
            data=ActiveScreenChangedEvent(
                active_screen=None,
                source=event.source,
                position=crs_event.get_position(),
            ),
        )

    async def handle_client_monitors_update(self, event: CommandEvent):
        """A client's monitor list changed (display added/removed/resized).

        The service-layer subscriber updates the stored monitor list,
        reconciles placements against the new ids, and pushes refreshed
        edge bindings.
        """
        if not event.source:
            self._logger.warning("Dropped client monitors update without a sender")
            return
        upd = ClientMonitorsUpdateCommandEvent.from_command_event(event)
        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_MONITORS_UPDATED,
            data=ClientMonitorsUpdatedEvent(
                client_uid=event.source,
                monitors=upd.get_monitors(),
            ),
        )

    async def handle_client_input_consent(self, event: CommandEvent):
        """A client's RemoteDesktop consent state."""
        upd = ClientInputConsentCommandEvent.from_command_event(event)
        state = upd.get_state()
        if not event.source or state not in (
            ClientInputConsentEvent.PENDING,
            ClientInputConsentEvent.GRANTED,
            ClientInputConsentEvent.DENIED,
        ):
            self._logger.warning(
                "Dropped client input consent", source=event.source, state=state
            )
            return
        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_INPUT_CONSENT_CHANGED,
            data=ClientInputConsentEvent(
                client_uid=event.source,
                state=state,
                reason=upd.get_reason(),
            ),
        )


class ClientCommandHandler(CommandHandler):
    """Commands the server sends to a client."""

    ACCEPTED = {
        CommandEvent.CROSS_SCREEN: "handle_cross_screen",
        CommandEvent.FORCE_SCREEN_CHANGE: "handle_force_screen_change",
        CommandEvent.CLIENT_TOPOLOGY: "handle_client_topology",
    }

    async def handle_cross_screen(self, event: CommandEvent):
        """The server hands the cursor to this client."""
        if event.target == "server":
            # Only a client returns the cursor to the server.
            self._logger.warning("Dropped a return sent to a client")
            return
        crs_event = CrossScreenCommandEvent().from_command_event(event)
        # Carry landing coords + target monitor inside the same
        # event that flips ``_is_active`` so a parallel
        # POSITION_ACTION on the mouse stream can't race the
        # activation and get dropped by the ``_is_active`` gate.
        pos_x, pos_y = crs_event.get_position()
        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_ACTIVE,
            data=ClientActiveEvent(
                client_uid=event.target,
                client_monitor_id=crs_event.get_client_monitor_id(),
                position_x=pos_x,
                position_y=pos_y,
                entry_edge=crs_event.get_entry_edge(),
            ),
        )

    async def handle_force_screen_change(self, event: CommandEvent):
        if event.params.get("force", False):
            await self.event_bus.dispatch(
                event_type=BusEventType.CLIENT_INACTIVE, data=None
            )

    async def handle_client_topology(self, event: CommandEvent):
        """Translate a server-pushed topology into a local bus event."""
        topo = ClientTopologyCommandEvent.from_command_event(event)
        await self.event_bus.dispatch(
            event_type=BusEventType.CLIENT_TOPOLOGY_UPDATED,
            data=ClientTopologyUpdatedEvent(
                edge_bindings=topo.get_edge_bindings(),
                server_bbox=topo.get_server_bbox(),
                intra_client_bindings=topo.get_intra_client_bindings(),
            ),
        )
