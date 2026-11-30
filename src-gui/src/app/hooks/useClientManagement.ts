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

import {useCallback, useState} from 'react';
import {ClientObj, MonitorInfo, MonitorPlacement} from '../api/Interface';

interface Client {
    id: string;
    uid?: string;
    name: string;
    ips?: string[];
    status: 'online' | 'offline';
    connectedAt?: Date;
    monitors?: MonitorInfo[];
    placements?: MonitorPlacement[];
}

export function isPlaced(client: {placements?: MonitorPlacement[]}): boolean {
    return (client.placements?.length ?? 0) > 0;
}

/**
 * Hook to manage client state consistently.
 * Clients are matched by device id only.
 */
export function useClientManagement() {
    const [clients, setClients] = useState<Client[]>([]);

    // Calculate connected count directly from clients to avoid sync issues
    const connectedCount = clients.filter(c => c.status === 'online').length;

    /**
     * Find an existing client: the device id is the only key.
     */
    const findExistingClient = useCallback((clientData: ClientObj, clientList: Client[]) => {
        return clientData.uid ? clientList.find(c => c.uid === clientData.uid) : undefined;
    }, []);

    /**
     * Stable id for the list: the device id. Old records without one fall back
     * to their name, for display only.
     */
    const generateClientId = useCallback((clientData: ClientObj) => {
        return clientData.uid || `name:${clientData.host_name}`;
    }, []);

    /**
     * Create a new Client object from backend data
     */
    const createClient = useCallback((clientData: ClientObj, connected: boolean): Client => {
        return {
            id: generateClientId(clientData),
            uid: clientData.uid || undefined,
            name: clientData.host_name,
            ips: clientData.ip_addresses,
            status: connected ? 'online' : 'offline' as const,
            connectedAt: connected
                ? new Date(clientData.last_connection_date || clientData.first_connection_date)
                : undefined,
            monitors: clientData.monitors,
            placements: clientData.placements,
        };
    }, [generateClientId]);

    /**
     * Update client status (connected/disconnected)
     */
    const updateClientStatus = useCallback((clientData: ClientObj, connected: boolean) => {
        console.log(`[ClientManagement] ${connected ? 'Connecting' : 'Disconnecting'} client:`, clientData);

        setClients(prev => {
            const existing = findExistingClient(clientData, prev);

            if (existing) {
                console.log(`[ClientManagement] Found existing client:`, existing.id);

                // Update existing client
                const updated = prev.map(c => {
                    if (c.id === existing.id) {
                        return {
                            ...c,
                            uid: clientData.uid || c.uid,
                            name: clientData.host_name || c.name,
                            ips: clientData.ip_addresses || c.ips,
                            status: connected ? 'online' as const : 'offline' as const,
                            connectedAt: connected
                                ? new Date(clientData.last_connection_date || clientData.first_connection_date)
                                : c.connectedAt,
                            // Preserve cached monitors when the status payload doesn't carry them (transient).
                            monitors: clientData.monitors ?? c.monitors,
                            placements: clientData.placements ?? c.placements,
                        };
                    }
                    return c;
                });

                return updated;
            } else {
                console.log(`[ClientManagement] Adding new client`);

                // Add new client
                const newClient = createClient(clientData, connected);

                return [...prev, newClient];
            }
        });
    }, [findExistingClient, createClient]);

    /**
     * Remove a client
     */
    const removeClient = useCallback((clientId: string) => {
        setClients(prev => {
            return prev.filter(c => c.id !== clientId);
        });
    }, []);

    /**
     * Disconnect all clients (when stopping the server)
     */
    const disconnectAll = useCallback(() => {
        setClients(prev => prev.map(c => ({...c, status: 'offline' as const})));
    }, []);

    /**
     * Complete state reset
     */
    const reset = useCallback(() => {
        setClients([]);
    }, []);

    return {
        clients,
        connectedCount,
        updateClientStatus,
        removeClient,
        disconnectAll,
        reset,
    };
}
