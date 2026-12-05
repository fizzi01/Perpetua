import {describe, expect, it} from 'vitest';

import type {LayoutIssue, LayoutStatus} from '../api/Interface';
import {asEdited, placementsForEditor} from './layout';

const stored = {client_uid: 'c1', client_monitor_id: 0, workspace_x: 1920, workspace_y: 0, width: 1920, height: 1080};
const box = (x: number, y: number) => ({client_monitor_id: 0, workspace_x: x, workspace_y: y, width: 1920, height: 1080});

function issue(state: LayoutIssue['state'], mid = 0): LayoutIssue {
    return {client_uid: 'c1', client_monitor_id: mid, kind: 'overlap_server', state, other: null, delta: null, message: ''};
}

function status(over: Partial<LayoutStatus>): Partial<LayoutStatus> {
    return {layout_issues: [], layout_in_force: {c1: [box(1920, 0)]}, layout_inactive: {c1: []}, ...over};
}

describe('placementsForEditor', () => {
    it('keeps the stored placements when the daemon sent no layout in force', () => {
        expect(placementsForEditor([stored], {})).toEqual([stored]);
    });

    it('an untouched placement is active where it is', () => {
        expect(placementsForEditor([stored], status({}))).toEqual([{...stored, state: 'active'}]);
    });

    it('an adjusted placement starts where it routes', () => {
        const out = placementsForEditor([stored], status({
            layout_issues: [issue('adjusted')], layout_in_force: {c1: [box(3840, 0)]},
        }));
        expect(out).toEqual([{...stored, workspace_x: 3840, state: 'adjusted'}]);
    });

    it('an error starts at its last valid position and keeps the requested one', () => {
        const out = placementsForEditor([stored], status({
            layout_issues: [issue('error')], layout_in_force: {c1: [box(1920, 540)]},
        }));
        expect(out).toEqual([{...stored, workspace_y: 540, state: 'error', intent: stored}]);
    });

    it('an error out of routing stays where it was requested', () => {
        const out = placementsForEditor([stored], status({layout_issues: [issue('error')], layout_in_force: {c1: []}}));
        expect(out).toEqual([{...stored, state: 'error'}]);
    });

    it('a ghost keeps its stored position, even with an error on it', () => {
        const out = placementsForEditor([stored], status({
            layout_issues: [issue('error')], layout_in_force: {c1: []}, layout_inactive: {c1: [0]},
        }));
        expect(out).toEqual([{...stored, state: 'inactive'}]);
    });

    it('an edit drops the verdict', () => {
        expect(asEdited({...stored, state: 'error', intent: stored})).toEqual(stored);
    });
});
