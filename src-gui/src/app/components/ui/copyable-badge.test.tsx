import {act, cleanup, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {abbreviateToWidth, CopyableBadge} from './copyable-badge';

const measure = (text: string) => Array.from(text).length * 8;
afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
});

describe('adaptive middle abbreviation', () => {
    it('keeps the complete value when it fits and uses available space otherwise', () => {
        expect(abbreviateToWidth('ABCDEFGHIJKL', 96, measure)).toBe('ABCDEFGHIJKL');
        expect(abbreviateToWidth('ABCDEFGHIJKL', 64, measure)).toBe('ABCD…JKL');
        expect(abbreviateToWidth('ABCDEFGHIJKL', 40, measure)).toBe('AB…KL');
        expect(abbreviateToWidth('ABCDEFGHIJKL', 8, measure)).toBe('…');
        expect(abbreviateToWidth('ABCDEFGHIJKL', 4, measure)).toBe('');
    });

    it('does not split Unicode code points', () => {
        expect(abbreviateToWidth('😀😁😂😃😄😅', 40, measure)).toBe('😀😁…😄😅');
    });

    it('responds to resizing and always copies the complete value', () => {
        let width = 64;
        let resize = () => {};
        const disconnect = vi.fn();
        vi.stubGlobal('ResizeObserver', class {
            constructor(callback: () => void) { resize = callback; }
            observe() {}
            disconnect = disconnect;
        });
        vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => width);
        vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function (this: HTMLElement) {
            return measure(this.textContent || '');
        });
        const writeText = vi.fn(() => Promise.resolve());
        vi.stubGlobal('navigator', {clipboard: {writeText}});
        const {unmount} = render(<CopyableBadge fullText="ABCDEFGHIJKL" label="UID"/>);
        const badge = screen.getByRole('button', {name: 'Click to copy: ABCDEFGHIJKL'});
        expect(badge).toHaveTextContent('ABCD…JKL');
        act(() => { width = 96; resize(); });
        expect(badge).toHaveTextContent('ABCDEFGHIJKL');
        act(() => { width = 40; resize(); });
        expect(badge).toHaveTextContent('AB…KL');
        fireEvent.click(badge);
        expect(writeText).toHaveBeenCalledWith('ABCDEFGHIJKL');
        expect(badge).toHaveTextContent('Copied!');
        unmount();
        expect(disconnect).toHaveBeenCalled();
    });
});
