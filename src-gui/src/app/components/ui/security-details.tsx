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
import {Lock, ShieldAlert} from 'lucide-react';
import {abbreviateText, CopyableBadge} from './copyable-badge';

/** One "label: value" line of a Security section. */
export function SecurityRow({label, children}: {label: string; children: ReactNode}) {
    return (
        <div className="flex items-center justify-between gap-3 text-xs">
            <div style={{color: 'var(--app-text-muted)'}}>{label}</div>
            <div className="min-w-0 truncate text-right" style={{color: 'var(--app-text-secondary)'}}>
                {children}
            </div>
        </div>
    );
}

/** Whether traffic is encrypted and peers verified, with a short explanation. */
export function EncryptionStatus({secure, detail}: {secure: boolean; detail: string}) {
    return (
        <div className="flex items-start gap-2">
            {secure
                ? <Lock size={18} style={{color: 'var(--app-success, #22c55e)', flexShrink: 0}}/>
                : <ShieldAlert size={18} style={{color: 'var(--app-warning, #f59e0b)', flexShrink: 0}}/>}
            <div>
                <p style={{color: 'var(--app-text-primary)'}}>
                    {secure ? 'Encrypted and verified' : 'Not protected'}
                </p>
                <p className="text-xs" style={{color: 'var(--app-text-muted)'}}>{detail}</p>
            </div>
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
