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

import {ReactNode} from 'react';
import {Lock, ShieldAlert, ShieldOff} from 'lucide-react';
import {abbreviateText, CopyableBadge} from './copyable-badge';

/** One "label: value" line of a Security section. */
export function SecurityRow({label, children}: {label: string; children: ReactNode}) {
    // No overflow clipping here: the copy badge grows slightly on hover.
    return (
        <div className="flex items-center justify-between gap-3 text-xs">
            <div style={{color: 'var(--app-text-muted)'}}>{label}</div>
            <div className="flex min-w-0 justify-end text-right" style={{color: 'var(--app-text-secondary)'}}>
                {children}
            </div>
        </div>
    );
}

/** Encryption state: protected, not protected, or no session (null). */
export function EncryptionStatus({secure}: {secure: boolean | null}) {
    const [Icon, color, text] = secure === null
        ? [ShieldOff, 'var(--app-text-muted)', 'Not connected']
        : secure
            ? [Lock, 'var(--app-success, #22c55e)', 'Encrypted and verified']
            : [ShieldAlert, 'var(--app-warning, #f59e0b)', 'Not protected'];
    return (
        <div className="flex items-center gap-2">
            <Icon size={18} style={{color, flexShrink: 0}}/>
            <span style={{color: 'var(--app-text-primary)'}}>{text}</span>
        </div>
    );
}

/** A device id, abbreviated and copyable. */
export function DeviceIdBadge({deviceId, owner}: {deviceId: string; owner: string}) {
    if (!deviceId) return <span>Not created yet</span>;
    return (
        <CopyableBadge
            fullText={deviceId}
            displayText={abbreviateText(deviceId, 6, 4)}
            titleText={`Click to copy the ${owner} Device ID: ${deviceId}`}
        />
    );
}

export function formatKey(algorithm?: string, size?: number | null): string {
    if (algorithm === 'EC' && size === 256) return 'ECDSA P-256';
    if (!algorithm) return 'Unknown';
    return size ? `${algorithm} ${size}` : algorithm;
}
