import {act, cleanup, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import LayoutEditorWindow, {type LayoutEditorInitPayload} from './LayoutEditorWindow';
import {emit} from '@tauri-apps/api/event';

const handlers = new Map<string, (event: {payload: LayoutEditorInitPayload}) => void>();
vi.mock('@tauri-apps/api/event', () => ({
    listen: vi.fn((name: string, callback: (event: {payload: LayoutEditorInitPayload}) => void) => {
        handlers.set(name, callback);
        return Promise.resolve(() => handlers.delete(name));
    }),
    emit: vi.fn(() => Promise.resolve()),
}));
vi.mock('@tauri-apps/api/window', () => ({
    getCurrentWindow: () => ({
        onCloseRequested: () => Promise.resolve(() => {}),
        hide: () => Promise.resolve(),
    }),
}));

const monitor = {monitor_id: 0, min_x: 0, min_y: 0, max_x: 1920, max_y: 1080, is_primary: true};
function init(clients: LayoutEditorInitPayload['clients'], preselectClientUid: string | undefined = 'new-client') {
    act(() => handlers.get('layout-editor:init')?.({payload: {
        serverMonitors: [monitor], clients, placements: [], preselectClientUid,
    }}));
}

afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.clearAllMocks();
    handlers.clear();
});

describe('Layout editor monitor discovery', () => {
    it('waits for the selected client and enables saving when its monitors arrive', async () => {
        await act(async () => { render(<LayoutEditorWindow/>); });
        expect(screen.getByRole('button', {name: 'Save Layout'})).toBeDisabled();
        init([]);
        expect(screen.getByRole('status')).toHaveTextContent('Waiting for the client');
        expect(screen.queryByText('All monitors placed')).not.toBeInTheDocument();
        init([{uid: 'new-client', name: 'Laptop', monitors: []}]);
        fireEvent.click(screen.getByRole('button', {name: 'Save Layout'}));
        expect(emit).not.toHaveBeenCalledWith('layout-editor:save', expect.anything());
        init([{uid: 'new-client', name: 'Laptop', monitors: [monitor]}]);
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
        expect(screen.getByText('Laptop')).toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Save Layout'})).toBeEnabled();
    });

    it('explains a slow connection and still accepts monitors arriving later', async () => {
        vi.useFakeTimers();
        await act(async () => { render(<LayoutEditorWindow/>); });
        init([]);
        act(() => { vi.advanceTimersByTime(15000); });
        expect(screen.getByRole('status')).toHaveTextContent('Check that the client is connected');
        expect(screen.getByRole('button', {name: 'Cancel'})).toBeEnabled();
        init([{uid: 'new-client', name: 'Laptop', monitors: [monitor]}]);
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Save Layout'})).toBeEnabled();
    });
});
