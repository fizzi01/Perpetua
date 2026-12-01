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

import {useCallback, useEffect, useRef, useState} from 'react';
import {Server} from 'lucide-react';
import {ScrollArea} from './scrollbar';
import {CommandType, EventType, PairedServer} from '../../api/Interface';
import {listenCommand} from '../../api/Listener';
import {listPairedServers, unpairServer} from '../../api/Sender';
import {abbreviateText, CopyableBadge} from './copyable-badge';

interface PairedServersPanelProps {
    onError: (message: string, detail?: string) => void;
}

// A second click within this window confirms the unpairing.
const CONFIRM_WINDOW_MS = 4000;

function lastUsed(server: PairedServer): string {
    if (!server.last_connected) return 'Never connected';
    const when = new Date(server.last_connected * 1000).toLocaleString();
    return server.last_address ? `Last used ${when} at ${server.last_address}` : `Last used ${when}`;
}

/** Servers this client is paired with, each one removable. */
export function PairedServersPanel({onError}: PairedServersPanelProps) {
    const [servers, setServers] = useState<PairedServer[]>([]);
    const [confirming, setConfirming] = useState<string | null>(null);
    const [busy, setBusy] = useState<string | null>(null);
    // The caller may pass a new callback on every render: keep the latest
    // without registering the listeners again.
    const onErrorRef = useRef(onError);
    onErrorRef.current = onError;

    const refresh = useCallback(() => {
        listPairedServers().catch((err) =>
            onErrorRef.current('Cannot read the paired servers', String(err)),
        );
    }, []);

    useEffect(() => {
        const registrations = [
            listenCommand(EventType.CommandSuccess, CommandType.ListPairedServers, (data) => {
                setServers((data.data?.result?.servers as PairedServer[]) ?? []);
            }),
            listenCommand(EventType.CommandSuccess, CommandType.UnpairServer, () => {
                setBusy(null);
                refresh();
            }),
            listenCommand(EventType.CommandError, CommandType.UnpairServer, (data) => {
                setBusy(null);
                onErrorRef.current('Cannot unpair the server', data.data?.error);
            }),
        ];
        refresh();
        return () => {
            registrations.forEach((registration) => registration.then((unlisten) => unlisten()));
        };
    }, [refresh]);

    useEffect(() => {
        if (!confirming) return;
        const timer = setTimeout(() => setConfirming(null), CONFIRM_WINDOW_MS);
        return () => clearTimeout(timer);
    }, [confirming]);

    const handleUnpair = (deviceId: string) => {
        if (confirming !== deviceId) {
            setConfirming(deviceId);
            return;
        }
        setConfirming(null);
        setBusy(deviceId);
        unpairServer(deviceId).catch((err) => {
            setBusy(null);
            onErrorRef.current('Cannot unpair the server', String(err));
        });
    };

    if (servers.length === 0) {
        return (
            <p className="text-xs" style={{color: 'var(--app-text-muted)'}}>
                No paired servers. A server is paired the first time you connect to it with its OTP.
            </p>
        );
    }

    return (
        <ScrollArea extraPadding="pl-2.5" className="max-h-60 overflow-y-auto custom-scrollbar w-full">
            <ul className="space-y-2">
                {servers.map((server) => (
                    <li key={server.device_id}
                        className="flex items-center gap-3 p-3 rounded-lg border"
                        style={{backgroundColor: 'var(--app-bg-secondary)', borderColor: 'var(--app-border)'}}
                    >
                        <Server size={18} style={{color: 'var(--app-primary)', flexShrink: 0}}/>
                        <div className="flex-1 min-w-0">
                            <p className="text-sm font-semibold truncate"
                               style={{color: 'var(--app-text-primary)'}}
                            >
                                {server.name || 'Unnamed server'}
                                {server.in_use && (
                                    <span className="ml-2 text-xs font-normal" style={{color: 'var(--app-success, #22c55e)'}}>
                                        in use
                                    </span>
                                )}
                            </p>
                            <p className="text-xs break-words [overflow-wrap:anywhere]" style={{color: 'var(--app-text-muted)'}}>
                                {lastUsed(server)}
                            </p>
                            <CopyableBadge
                                fullText={server.device_id}
                                displayText={abbreviateText(server.device_id, 6, 4)}
                                titleText={`Click to copy the server Device ID: ${server.device_id}`}
                                className="mt-1"
                            />
                        </div>
                        <button
                            type="button"
                            onClick={() => handleUnpair(server.device_id)}
                            disabled={busy === server.device_id}
                            className="cursor-pointer shrink-0 px-3 py-1.5 rounded-md text-xs font-semibold transition-opacity"
                            style={{
                                backgroundColor: confirming === server.device_id ? 'var(--app-danger)' : 'var(--app-bg-tertiary)',
                                color: confirming === server.device_id ? 'white' : 'var(--app-danger)',
                                opacity: busy === server.device_id ? 0.6 : 1,
                            }}
                            title="Forget this server: connecting again will need its OTP"
                        >
                            {confirming === server.device_id ? 'Confirm' : 'Unpair'}
                        </button>
                    </li>
                ))}
            </ul>
        </ScrollArea>
    );
}
