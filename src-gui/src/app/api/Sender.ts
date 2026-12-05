/*
 * Perpetua - open-source and cross-platform KVM software.
 * Copyright (c) 2026 Federico Izzi.
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 *
 */

import {invoke} from '@tauri-apps/api/core';
import {getType} from '../api/Utility';
import {CommandType, MonitorPlacement, StreamType} from '../api/Interface';

// -- SERVER-SPECIFIC API CALLS --

export function startServer(): Promise<void> {
    return invoke(getType(CommandType, CommandType.StartServer));
}

export function stopServer(): Promise<void> {
    return invoke(getType(CommandType, CommandType.StopServer));
}

export function removeClient(client_uid: string): Promise<void> {
    return invoke(getType(CommandType, CommandType.RemoveClient), {clientUid: client_uid});
}

export function listPairedServers(): Promise<void> {
    return invoke(getType(CommandType, CommandType.ListPairedServers));
}

export function unpairServer(device_id: string): Promise<void> {
    return invoke(getType(CommandType, CommandType.UnpairServer), {deviceId: device_id});
}

export function approveClient(client_uid: string): Promise<void> {
    return invoke(getType(CommandType, CommandType.ApproveClient), {
        clientUid: client_uid,
    });
}

export function denyClient(client_uid: string): Promise<void> {
    return invoke(getType(CommandType, CommandType.DenyClient), {clientUid: client_uid});
}

// Snake-case keys match the daemon's expected dict shape.
function toWirePlacement(p: MonitorPlacement) {
    return {
        client_monitor_id: p.client_monitor_id,
        workspace_x: p.workspace_x,
        workspace_y: p.workspace_y,
        width: p.width,
        height: p.height,
    };
}

/** Persist a client's workspace placements. */
export function setClientLayout(
    clientUid: string,
    placements: MonitorPlacement[],
): Promise<void> {
    return invoke(getType(CommandType, CommandType.SetClientLayout), {
        clientUid,
        placements: placements.map(toWirePlacement),
    });
}

/** Persist the placements of several clients at once (client uid -> placements). */
export function setLayout(layout: Record<string, MonitorPlacement[]>): Promise<void> {
    const wire: Record<string, ReturnType<typeof toWirePlacement>[]> = {};
    for (const [uid, placements] of Object.entries(layout)) {
        wire[uid] = placements.map(toWirePlacement);
    }
    return invoke(getType(CommandType, CommandType.SetLayout), {layout: wire});
}

/** Tell the daemon the admin saw the automatic layout changes of `resolutionId`. */
export function ackLayoutUpdate(resolutionId: string): Promise<void> {
    return invoke(getType(CommandType, CommandType.AckLayoutUpdate), {resolutionId});
}

export function saveServerConfig(host: string, port: number, sslEnabled: boolean): Promise<void> {
    return invoke(getType(CommandType, CommandType.SetServerConfig), {host, port, sslEnabled});
}

/** Ask the daemon to enumerate local interfaces for the bind-address picker. */
export function listNetworkInterfaces(): Promise<void> {
    return invoke(getType(CommandType, CommandType.ListNetworkInterfaces));
}

export function shareCertificate(timeout: number): Promise<void> {
    return invoke(getType(CommandType, CommandType.ShareCertificate), {timeout});
}

// -- CLIENT-SPECIFIC API CALLS --

export function startClient(): Promise<void> {
    return invoke(getType(CommandType, CommandType.StartClient));
}

export function stopClient(): Promise<void> {
    return invoke(getType(CommandType, CommandType.StopClient));
}

export function setOtp(otp: string): Promise<void> {
    return invoke(getType(CommandType, CommandType.SetOtp), {otp});
}

export function requestPairing(): Promise<void> {
    return invoke(getType(CommandType, CommandType.RequestPairing));
}

export function chooseServer(uid: string): Promise<void> {
    return invoke(getType(CommandType, CommandType.ChooseServer), {uid});
}

export function saveClientConfig(serverHost: string, serverHostname: string, serverPort: number, sslEnabled: boolean, autoReconnect: boolean): Promise<void> {
    return invoke(getType(CommandType, CommandType.SetClientConfig), {
        serverHost,
        serverHostname,
        serverPort,
        sslEnabled,
        autoReconnect
    });
}

// -- GENERAL API CALLS --

export function chooseService(service: 'client' | 'server'): Promise<void> {
    console.log(`[Sender] Choosing service: ${service}`);
    return invoke(getType(CommandType, CommandType.ServiceChoice), {service});
}

export function getStatus(): Promise<any> {
    return invoke(getType(CommandType, CommandType.Status));
}

export function enableStream(streamType: StreamType): Promise<void> {
    return invoke(getType(CommandType, CommandType.EnableStream), {streamType});
}

export function disableStream(streamType: StreamType): Promise<void> {
    return invoke(getType(CommandType, CommandType.DisableStream), {streamType});
}

export function switchTrayIcon(active: boolean): void {
    try {
        invoke("switch_tray_icon", {active});
    } catch (error) {
        console.error("Failed to switch tray icon:", error);
    }
}

export function getLocalIpAddress(): Promise<string> {
    return invoke("get_local_ip");
}

// -- OS-LEVEL PERMISSIONS (macOS gate) --

export function getPermissions(): Promise<void> {
    return invoke(getType(CommandType, CommandType.GetPermissions));
}

/**
 * Trigger the OS permission prompt / open System Settings.
 * @param permissionType Optional specific permission (e.g. "accessibility");
 *                        when omitted the daemon requests every missing one.
 */
export function requestPermissions(permissionType?: string): Promise<void> {
    return invoke(getType(CommandType, CommandType.RequestPermissions), {permissionType});
}