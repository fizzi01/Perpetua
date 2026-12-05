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

describe('Layout editor and the layout in force', () => {
    const laptop = {uid: 'c1', name: 'Laptop', monitors: [monitor]};
    const right = {client_uid: 'c1', client_monitor_id: 0, workspace_x: 1920, workspace_y: 0, width: 1920, height: 1080};
    const ghost = {client_uid: 'c1', client_monitor_id: 5, workspace_x: -5000, workspace_y: 0, width: 800, height: 600, state: 'inactive' as const};

    function initWith(payload: Partial<LayoutEditorInitPayload>) {
        act(() => handlers.get('layout-editor:init')?.({payload: {
            serverMonitors: [monitor], clients: [laptop], placements: [], ...payload,
        }}));
    }

    async function savedPlacements() {
        // Save closes the editor once the emit settles: let that happen first.
        await act(async () => { fireEvent.click(screen.getByRole('button', {name: 'Save Layout'})); });
        const call = vi.mocked(emit).mock.calls.find(([name]) => name === 'layout-editor:save');
        return (call?.[1] as {placements: unknown[]}).placements;
    }

    it('hides ghosts, counts them, shows them on demand and saves them until forgotten', async () => {
        await act(async () => { render(<LayoutEditorWindow/>); });
        initWith({placements: [right, ghost]});
        expect(screen.getByText('1 inactive')).toBeInTheDocument();
        expect(screen.queryByRole('button', {name: 'Laptop monitor 5'})).not.toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', {name: 'Show inactive monitors'}));
        expect(screen.getByRole('button', {name: 'Laptop monitor 5'})).toBeInTheDocument();
        expect(await savedPlacements()).toEqual([right, ghost]);

        vi.mocked(emit).mockClear();
        initWith({placements: [right, ghost]});
        fireEvent.click(screen.getByRole('button', {name: 'Show inactive monitors'}));
        fireEvent.click(screen.getByRole('button', {name: 'Forget Laptop monitor 5'}));
        expect(screen.queryByText('1 inactive')).not.toBeInTheDocument();
        expect(await savedPlacements()).toEqual([right]);
    });

    it('the inactive toggle is an eye that says what it does', async () => {
        await act(async () => { render(<LayoutEditorWindow/>); });
        initWith({placements: [right, ghost]});
        const toggle = screen.getByRole('button', {name: 'Show inactive monitors'});
        expect(toggle).toHaveAttribute('aria-pressed', 'false');
        expect(toggle.querySelector('[data-icon="eye-off"]')).not.toBeNull();

        await act(async () => { fireEvent.focus(toggle); });
        expect(await screen.findByRole('tooltip')).toHaveTextContent('Show the placements of monitors that are not connected');

        fireEvent.click(toggle);
        const pressed = screen.getByRole('button', {name: 'Hide inactive monitors'});
        expect(pressed).toHaveAttribute('aria-pressed', 'true');
        expect(pressed.querySelector('[data-icon="eye"]')).not.toBeNull();
        expect(screen.getByRole('button', {name: 'Laptop monitor 5'})).toBeInTheDocument();
    });

    it('many issues fold into their counts, and the list scrolls instead of growing', async () => {
        await act(async () => { render(<LayoutEditorWindow/>); });
        const issue = {client_uid: 'c1', kind: 'overlap_server' as const, other: null, delta: null, message: 'Monitor overlaps server monitor 1'};
        initWith({
            placements: [right],
            issues: [
                ...[0, 1, 2].map((m) => ({...issue, client_monitor_id: m, state: 'error' as const})),
                {...issue, client_monitor_id: 3, state: 'adjusted' as const},
            ],
        });
        expect(screen.queryByRole('list', {name: 'Layout issues'})).not.toBeInTheDocument();
        const summary = screen.getByRole('button', {name: /3 errors.*1 moved automatically/});
        expect(summary).toHaveAttribute('aria-expanded', 'false');

        fireEvent.click(summary);
        const list = screen.getByRole('list', {name: 'Layout issues'});
        expect(list.querySelectorAll('li')).toHaveLength(4);
        expect(list).toHaveClass('max-h-28', 'overflow-y-auto');
        expect(summary).toHaveAttribute('aria-expanded', 'true');

        fireEvent.click(summary);
        expect(screen.queryByRole('list', {name: 'Layout issues'})).not.toBeInTheDocument();
    });

    it('the canvas takes the height the issues leave, not a fixed share of the window', async () => {
        const observers: Array<{cb: ResizeObserverCallback; el?: Element}> = [];
        vi.stubGlobal('ResizeObserver', class {
            private entry: {cb: ResizeObserverCallback; el?: Element};
            constructor(cb: ResizeObserverCallback) { this.entry = {cb}; observers.push(this.entry); }
            observe(el: Element) { this.entry.el = el; }
            unobserve() {}
            disconnect() {}
        });
        try {
            await act(async () => { render(<LayoutEditorWindow/>); });
            initWith({placements: [right]});
            act(() => observers.forEach(({cb, el}) => el && cb(
                [{contentRect: {height: 500, width: 800}} as ResizeObserverEntry], {} as ResizeObserver,
            )));
            const canvas = [...document.querySelectorAll<HTMLElement>('div')].find((d) => d.style.minHeight === '476px');
            expect(canvas).toBeDefined();
        } finally {
            vi.unstubAllGlobals();
        }
    });

    it('takes a refresh as a whole until the admin edits', async () => {
        await act(async () => { render(<LayoutEditorWindow/>); });
        initWith({placements: [right]});
        const moved = {...right, workspace_y: 100};
        initWith({placements: [moved]});
        expect(await savedPlacements()).toEqual([moved]);

        vi.mocked(emit).mockClear();
        initWith({placements: [right]});
        fireEvent.keyDown(screen.getByRole('button', {name: 'Laptop monitor 0'}), {key: 'ArrowDown'});
        initWith({placements: [moved]});
        expect(await savedPlacements()).toEqual([{...right, workspace_y: 1}]);
    });

    it('a moved placement is the admin\'s: the daemon\'s verdict no longer applies', async () => {
        await act(async () => { render(<LayoutEditorWindow/>); });
        initWith({placements: [{...right, state: 'error', intent: {...right, workspace_y: 540}}]});
        fireEvent.keyDown(screen.getByRole('button', {name: 'Laptop monitor 0'}), {key: 'ArrowDown'});
        expect(screen.queryByTestId('intent-phantom')).not.toBeInTheDocument();
        expect(await savedPlacements()).toEqual([{...right, workspace_y: 1}]);
    });

    it('lists the issues to look at, not the ghosts', async () => {
        await act(async () => { render(<LayoutEditorWindow/>); });
        const issue = {client_uid: 'c1', client_monitor_id: 0, kind: 'overlap_server' as const, other: null, delta: null};
        initWith({
            placements: [{...right, state: 'adjusted'}, ghost],
            issues: [
                {...issue, state: 'adjusted', message: 'Monitor 0 overlaps server monitor 1'},
                {...issue, client_monitor_id: 5, kind: 'unknown_monitor', state: 'inactive', message: 'Monitor 5 is not connected to the client'},
            ],
        });
        const banner = screen.getByRole('list', {name: 'Layout issues'});
        expect(banner).toHaveTextContent('Laptop: Monitor 0 overlaps server monitor 1 (moved automatically)');
        expect(banner).not.toHaveTextContent('Monitor 5');
    });

    it('draws where an error asks to be, apart from where it routes', async () => {
        await act(async () => { render(<LayoutEditorWindow/>); });
        initWith({placements: [right]});
        expect(screen.queryByTestId('intent-phantom')).not.toBeInTheDocument();
        initWith({placements: [{...right, state: 'error', intent: {...right, workspace_y: 540}}]});
        expect(screen.getByTestId('intent-phantom')).toBeInTheDocument();
    });
});
