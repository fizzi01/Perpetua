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

import type {AlertLevel} from '../../api/Interface';
import type {PlacementState} from '../../commons/layout';

/** The one colour per alert level: dot, editor outlines and issue banner. */
export const ALERT_COLOR: Record<AlertLevel, string> = {error: '#ef4444', update: '#3b82f6'};

/** Alert level a placement state shows; active and inactive show none. */
export function alertOfState(state: PlacementState | undefined): AlertLevel | null {
    if (state === 'error') return 'error';
    if (state === 'adjusted') return 'update';
    return null;
}

interface AlertDotProps {
    level: AlertLevel;
    title: string;
    className?: string;
}

export function AlertDot({level, title, className = ''}: AlertDotProps) {
    return (
        <span
            role="status"
            aria-label={title}
            title={title}
            className={`w-2.5 h-2.5 rounded-full ring-2 ring-[var(--app-bg)] ${className}`}
            style={{backgroundColor: ALERT_COLOR[level]}}
        />
    );
}
