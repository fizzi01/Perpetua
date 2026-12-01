import {act, cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';

import {PairedServersPanel} from './paired-servers-panel';
import {listPairedServers, unpairServer} from '../../api/Sender';
import {CommandType, EventType, PairedServer} from '../../api/Interface';

type CommandCallback = (data: {data?: {result?: unknown; error?: string}}) => void;
const listeners = new Map<string, CommandCallback>();

vi.mock('../../api/Listener', () => ({
    listenCommand: vi.fn((eventType: EventType, command: CommandType, callback: CommandCallback) => {
        listeners.set(`${eventType}:${command}`, callback);
        return Promise.resolve(() => listeners.delete(`${eventType}:${command}`));
    }),
}));

vi.mock('../../api/Sender', () => ({
    listPairedServers: vi.fn(() => Promise.resolve()),
    unpairServer: vi.fn(() => Promise.resolve()),
}));

const DEVICE = 'A'.repeat(52);

function server(overrides: Partial<PairedServer> = {}): PairedServer {
    return {
        device_id: DEVICE,
        name: 'studio',
        added_at: 1,
        last_connected: 0,
        last_address: '',
        in_use: false,
        ...overrides,
    };
}

function reply(command: CommandType, result: unknown) {
    act(() => listeners.get(`${EventType.CommandSuccess}:${command}`)?.({data: {result}}));
}

beforeEach(() => listeners.clear());
afterEach(() => {
    cleanup();
    vi.clearAllMocks();
});

describe('PairedServersPanel', () => {
    it('lists the paired servers', async () => {
        render(<PairedServersPanel onError={vi.fn()}/>);
        await waitFor(() => expect(listPairedServers).toHaveBeenCalled());
        reply(CommandType.ListPairedServers, {servers: [server({in_use: true})]});

        expect(screen.getByText('studio')).toBeTruthy();
        expect(screen.getByText('in use')).toBeTruthy();
    });

    it('unpairs only after a confirmation, then refreshes the list', async () => {
        render(<PairedServersPanel onError={vi.fn()}/>);
        await waitFor(() => expect(listPairedServers).toHaveBeenCalledTimes(1));
        reply(CommandType.ListPairedServers, {servers: [server()]});

        fireEvent.click(screen.getByRole('button', {name: 'Unpair'}));
        expect(unpairServer).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', {name: 'Confirm'}));
        expect(unpairServer).toHaveBeenCalledWith(DEVICE);

        reply(CommandType.UnpairServer, {device_id: DEVICE});
        expect(listPairedServers).toHaveBeenCalledTimes(2);
    });

    it('explains how a server gets paired when there is none', async () => {
        render(<PairedServersPanel onError={vi.fn()}/>);
        reply(CommandType.ListPairedServers, {servers: []});
        expect(screen.getByText(/No paired servers/)).toBeTruthy();
    });
});
