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

import {AnimatePresence, motion} from 'motion/react';
import {useLayoutEffect, useRef, useState} from 'react';

export interface CopyableBadgeProps {
    /** Full text to copy to clipboard */
    fullText: string;
    /** Optional alternative text; automatically shortened to fit the badge. */
    displayText?: string;
    /** Label to show before the text */
    label?: string;
    /** Title text on hover */
    titleText?: string;
    /** Callback when text is copied */
    onCopy?: (text: string) => void;
    /** Show copy icon */
    showIcon?: boolean;
    /** Custom className */
    className?: string;
    /** Custom styles */
    style?: React.CSSProperties;
}

export function CopyableBadge({
                                  fullText,
                                  displayText,
                                  label,
                                  titleText,
                                  onCopy,
                                  showIcon = true,
                                  className = '',
                                  style = {},
                              }: CopyableBadgeProps) {
    const [isCopied, setIsCopied] = useState(false);
    const textToDisplay = displayText || fullText;
    const [fittedText, setFittedText] = useState(textToDisplay);
    const textRef = useRef<HTMLSpanElement>(null);
    const measureRef = useRef<HTMLSpanElement>(null);

    useLayoutEffect(() => {
        const viewport = textRef.current;
        const measure = measureRef.current;
        if (!viewport || !measure) return;
        let disposed = false;
        const fit = () => {
            if (disposed) return;
            const available = viewport.clientWidth;
            if (available <= 0) return;
            setFittedText(abbreviateToWidth(textToDisplay, available, (text) => {
                measure.textContent = text;
                return measure.offsetWidth;
            }));
        };
        fit();
        const observer = new ResizeObserver(fit);
        observer.observe(viewport);
        // Font loading can change glyph widths without changing the container.
        document.fonts?.ready.then(fit);
        return () => {
            disposed = true;
            observer.disconnect();
        };
    }, [textToDisplay, label, showIcon]);

    const handleCopy = () => {
        navigator.clipboard.writeText(fullText);
        setIsCopied(true);
        onCopy?.(fullText);

        setTimeout(() => {
            setIsCopied(false);
        }, 1500);
    };

    const title = titleText || `Click to copy: ${fullText}`;

    return (
        <motion.button
            type="button"
            aria-label={title}
            initial={{
                // opacity: 0,
                // y: 5,
                backgroundColor: 'var(--app-bg-tertiary)',
                borderColor: 'var(--app-border)',
            }}
            animate={{
                // opacity: 1,
                // y: 0,
                backgroundColor: isCopied ? 'var(--app-success-bg)' : 'var(--app-bg-tertiary)',
                borderColor: isCopied ? 'var(--app-success)' : 'var(--app-border)',
            }}
            whileHover={{scale: 1.05}}
            whileTap={{scale: 0.95}}
            onClick={handleCopy}
            className={`cursor-pointer w-full min-w-0 max-w-full px-3 py-1 rounded-md flex items-center gap-2 transition-all ${className}`}
            style={{
                // The text must fit its parent, never size an auto grid column.
                contain: 'inline-size',
                color: isCopied ? 'var(--app-success)' : 'var(--app-text-muted)',
                border: isCopied ? '1px solid var(--app-success)' : '1px solid var(--app-border)',
                ...style,
            }}
            title={title}
        >
            <span className="relative flex flex-1 min-w-0 items-center gap-1 overflow-hidden text-xs font-mono text-left">
                {label && <span className="shrink-0" style={{visibility: isCopied ? 'hidden' : undefined}}>{label}:</span>}
                <span ref={textRef} className="relative block flex-1 min-w-0 overflow-hidden whitespace-nowrap"
                      style={{visibility: isCopied ? 'hidden' : undefined}}>
                    {fittedText}
                    <span ref={measureRef} aria-hidden="true"
                          className="absolute invisible pointer-events-none whitespace-pre w-max"/>
                </span>
                {isCopied && <span className="absolute inset-0 font-sans font-semibold">Copied!</span>}
            </span>
            {showIcon && (
                <AnimatePresence mode="wait">
                    {isCopied ? (
                        <motion.svg
                            key="check"
                            initial={{scale: 0, rotate: -180}}
                            animate={{scale: 1, rotate: 0}}
                            exit={{scale: 0, rotate: 180}}
                            className="shrink-0"
                            width="12"
                            height="12"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                        >
                            <polyline points="20 6 9 17 4 12"></polyline>
                        </motion.svg>
                    ) : (
                        <motion.svg
                            key="copy"
                            initial={{opacity: 0}}
                            animate={{opacity: 1}}
                            exit={{opacity: 0}}
                            className="shrink-0"
                            width="12"
                            height="12"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                        >
                            <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
                            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
                        </motion.svg>
                    )}
                </AnimatePresence>
            )}
        </motion.button>
    );
}

/**
 * Utility function to abbreviate long strings
 * @param text - The text to abbreviate
 * @param startChars - Number of characters to show at start (default: 8)
 * @param endChars - Number of characters to show at end (default: 4)
 * @returns Abbreviated string like "1a2b3c4d...xyz9"
 */
export function abbreviateText(text: string, startChars: number = 8, endChars: number = 4): string {
    if (text.length <= startChars + endChars + 3) {
        return text;
    }
    return `${text.slice(0, startChars)}...${text.slice(-endChars)}`;
}

/** Keep as many characters as fit, sharing them between the start and end. */
export function abbreviateToWidth(text: string, width: number, measure: (text: string) => number): string {
    if (measure(text) <= width) return text;
    const ellipsis = '…';
    if (measure(ellipsis) > width) return '';
    const chars = Array.from(text);
    const candidate = (count: number) => {
        const start = Math.ceil(count / 2);
        const end = Math.floor(count / 2);
        return chars.slice(0, start).join('') + ellipsis + (end ? chars.slice(-end).join('') : '');
    };
    let low = 0;
    let high = chars.length - 1;
    while (low < high) {
        const middle = Math.ceil((low + high) / 2);
        if (measure(candidate(middle)) <= width) low = middle;
        else high = middle - 1;
    }
    return candidate(low);
}
