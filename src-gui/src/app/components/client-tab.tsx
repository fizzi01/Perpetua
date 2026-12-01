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

import {useState, useEffect, useRef} from 'react';
import {Settings, Server, Wifi, Clock, Lock, Shield, ShieldAlert, Info, User} from 'lucide-react';
import {motion, AnimatePresence} from 'motion/react';

import {Switch} from "./ui/switch";

import {InlineNotification, Notification} from './ui/inline-notification';
import {PowerButton} from './ui/power-button';
import {ClientTabProps} from '../commons/Tab';
import {
    ClientConnectionInfo,
    ClientStatus,
    CommandType,
    EventType,
    InputConsent,
    NetworkInterfacesResult,
    ServerChoice,
    ServerFound,
    ServiceError,
    StreamType
} from '../api/Interface';
import {listenCommand, listenGeneralEvent} from '../api/Listener';
import {setOtp, startClient, stopClient, chooseServer, saveClientConfig, switchTrayIcon} from '../api/Sender';
import {useEventListeners} from '../hooks/useEventListeners';

import {parseStreams, isValidIpAddress} from '../api/Utility'
import {PermissionsPanel} from './ui/permissions-panel';
import {abbreviateText, CopyableBadge} from './ui/copyable-badge';
import {NetworkAddressesPopover, NetworkAddressEntry} from './ui/network-addresses-popover';
import {ServerSelectionPanel} from './ui/server-selection-panel';
import {OtpInputPanel} from './ui/otp-input-panel';
import {PairedServersPanel} from './ui/paired-servers-panel';
import {ActionButton} from './ui/action-button';
import { getLocalIpAddress, listNetworkInterfaces } from '../api/Sender';

function getClientPairingKey(state: ClientStatus) {
    const server = state.server_info;
    return [
        state.start_time || '',
        server.uid || '',
        server.host || '',
        server.hostname || '',
        server.port?.toString() || '',
    ].join('|');
}

export function ClientTab({onStatusChange, state}: ClientTabProps) {
    let previousState = useRef<ClientStatus | null>(null);

    const [clientHostname, setClientHostname] = useState(state.client_hostname || '');
    const [runningPending, setRunningPending] = useState(false);
    const [lifecycleReady, setLifecycleReady] = useState(false);
    const lifecycleReadyRef = useRef(false);
    const lifecycleGeneration = useRef(0);
    const operationSequence = useRef(0);
    const pendingOperation = useRef<'start' | 'stop' | null>(null);
    const runningRef = useRef(state.running);
    const connectedRef = useRef(state.connected);
    const cancelledStart = useRef(false);
    const seenStarts = useRef(new Set<string>(state.start_time ? [state.start_time] : []));
    const notificationSequence = useRef(0);
    const notificationTimers = useRef(new Set<ReturnType<typeof setTimeout>>());
    const notificationsMounted = useRef(false);
    useEffect(() => {
        notificationsMounted.current = true;
        return () => {
            notificationsMounted.current = false;
            notificationTimers.current.forEach(clearTimeout);
            notificationTimers.current.clear();
        };
    }, []);
    const [isRunning, setIsRunning] = useState(state.running);
    const [isConnected, setIsConnected] = useState(state.connected);
    const [isConnecting, setIsConnecting] = useState(false);
    const [showSecurity, setShowSecurity] = useState(false);
    const [showOptions, setShowOptions] = useState(false);
    const [showServers, setShowServers] = useState(false);
    const [showOtpInput, setShowOtpInput] = useState(state.otp_needed);
    const [showServerChoice, setShowServerChoice] = useState(state.service_choice_needed);
    const [availableServers, setAvailableServers] = useState<ServerFound[] | null>(() => {
        if (state.service_choice_needed && state.available_servers) {
            return state.available_servers;
        }
        return null;
    });
    const [currentConnection, setCurrentConnection] = useState<ClientConnectionInfo | null>(state.server_info);
    // const [autoConnect, setAutoConnect] = useState(false);
    const [autoReconnect, setAutoReconnect] = useState(state.server_info.auto_reconnect);
    const [enableMouse, setEnableMouse] = useState(parseStreams(state.streams_enabled).includes(StreamType.Mouse));
    const [enableKeyboard, setEnableKeyboard] = useState(parseStreams(state.streams_enabled).includes(StreamType.Keyboard));
    const [enableClipboard, setEnableClipboard] = useState(parseStreams(state.streams_enabled).includes(StreamType.Clipboard));
    const [hostname, setHostname] = useState(state.server_info.hostname || '');
    const [host, setHost] = useState(state.server_info.host || state.server_info.hostname || '');
    const [port, setPort] = useState(state.server_info.port ? state.server_info.port.toString() : '8080');
    const [connectionTime, setConnectionTime] = useState(() => {
            if (state.start_time) {
                let startDate = new Date(state.start_time);
                let now = new Date();
                return Math.floor((now.getTime() - startDate.getTime()) / 1000);
            }
            return 0;
        }
    );
    // const [dataUsage, setDataUsage] = useState(0);
    const [controlStatus, setControlStatus] = useState<'none' | 'controlled' | 'idle'>('none');
    const [notifications, setNotifications] = useState<Notification[]>([]);
    const [pendingForceStop, setPendingForceStop] = useState(false);
    // UID of a server the user picked that would replace a *different* saved
    // server. Non-null while the switch-confirmation panel is shown; the
    // actual ``chooseServer`` call is deferred until the user confirms.
    const [pendingSwitchUid, setPendingSwitchUid] = useState<string | null>(null);

    const listeners = useEventListeners('client-tab');

    const saveOptionsTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    // Tauri event callbacks need the latest OTP state synchronously; refs avoid
    // stale closures while React state still controls the visible panel.
    const currentPairingKeyRef = useRef(getClientPairingKey(state));
    const otpSubmittedPairingKeyRef = useRef<string | null>(null);

    // Every local address, not just the one that reaches the internet. On a
    // multi-homed client the route-probed address is often *not* the one the
    // server sees, so showing only that made the peer IP in the server's
    // approval prompt look like a different machine.
    const [networkAddresses, setNetworkAddresses] = useState<NetworkAddressEntry[]>([]);

    useEffect(() => {
        let settled = false;
        const done = () => {
            settled = true;
            listeners.removeListener('client-interfaces');
            listeners.removeListener('client-interfaces-error');
        };

        listenCommand(EventType.CommandSuccess, CommandType.ListNetworkInterfaces, (event) => {
            const result = event.data?.result as NetworkInterfacesResult | undefined;
            const addresses = (result?.interfaces ?? []).map(iface => ({
                address: iface.ip,
                interfaceName: iface.display_name || iface.name,
                copyValue: iface.ip,
            }));
            if (addresses.length) setNetworkAddresses(addresses);
            done();
        }).then(unlisten => listeners.addListenerOnce('client-interfaces', unlisten));

        listenCommand(EventType.CommandError, CommandType.ListNetworkInterfaces, () => {
            done();
        }).then(unlisten => listeners.addListenerOnce('client-interfaces-error', unlisten));

        listNetworkInterfaces().catch(() => done());

        // A daemon that predates the command answers with a generic error, so
        // the listener never fires: fall back to the single-address lookup
        // rather than showing nothing.
        setTimeout(() => {
            if (!settled) {
                done();
                getLocalIpAddress().then(ip => setNetworkAddresses([{address: ip, copyValue: ip}])).catch(() => undefined);
            }
        }, 5000);
    }, []);

    const resetOtpSubmissionSuppression = () => {
        otpSubmittedPairingKeyRef.current = null;
    };

    const markOtpSubmittedForCurrentPairing = () => {
        otpSubmittedPairingKeyRef.current = currentPairingKeyRef.current;
    };

    const isOtpSuppressedForCurrentPairing = () => {
        return otpSubmittedPairingKeyRef.current === currentPairingKeyRef.current;
    };

    const addNotification = (type: Notification['type'], message: string, description?: string, durationMs = 4000) => {
        if (!notificationsMounted.current) return;
        const newNotification: Notification = {
            id: `client-notification-${++notificationSequence.current}`,
            type,
            message,
            description,
        };
        setNotifications((prev) => [...prev, newNotification]);
        const timer = setTimeout(() => {
            notificationTimers.current.delete(timer);
            if (notificationsMounted.current) setNotifications(prev => prev.filter(n => n.id !== newNotification.id));
        }, durationMs);
        notificationTimers.current.add(timer);
    };

    const handleToggleSecurity = () => {
        setShowSecurity(!showSecurity);
        setShowOptions(false);
        setShowServers(false);
    };

    const handleToggleOptions = () => {
        setShowOptions(!showOptions);
        setShowSecurity(false);
        setShowServers(false);
    };

    const handleToggleServers = () => {
        setShowServers(!showServers);
        setShowSecurity(false);
        setShowOptions(false);
    };

    useEffect(() => {
        if (!isConnected) return;

        // const controlInterval = setInterval(() => {
        //   const random = Math.random();
        //   if (random > 0.9) {
        //     setControlStatus('controlled');
        //     addNotification('warning', 'Server is controlling', `${enableMouse ? 'Mouse' : ''}${enableMouse && enableKeyboard ? ' & ' : ''}${enableKeyboard ? 'Keyboard' : ''}`);
        //   } else if (random < 0.1) {
        //     setControlStatus('idle');
        //   }
        // }, 1000);

        const timeInterval = setInterval(() => {
            setConnectionTime(prev => prev + 1);
        }, 1000);

        // const dataInterval = setInterval(() => {
        //   setDataUsage(prev => prev + Math.random() * 30);
        // }, 2000);

        return () => {
            // clearInterval(controlInterval);
            clearInterval(timeInterval);
            // clearInterval(dataInterval);
        };
    }, [isConnected]);

    useEffect(() => {
        if (previousState.current === null) {
            previousState.current = state;
        } else if (JSON.stringify(previousState.current) !== JSON.stringify(state)) {
            previousState.current = state;
        } else {
            return; // No changes detected
        }
        console.log('[Client] State updated', state);
        onStatusChange(state.running);
        runningRef.current = state.running;
        connectedRef.current = state.connected;
        if (state.running && state.start_time && pendingOperation.current !== 'start') seenStarts.current.add(state.start_time);
        setIsRunning(state.running);
        switchTrayIcon(state.connected);
        setIsConnected(state.connected);

        setCurrentConnection(state.connection ?? state.server_info);
        setClientHostname(state.client_hostname || '');

        setHost(state.server_info.host || '');
        setHostname(state.server_info.hostname || '');
        setPort(state.server_info.port ? state.server_info.port.toString() : '');
        setAutoReconnect(state.server_info.auto_reconnect);
        setShowServerChoice(state.service_choice_needed);
        currentPairingKeyRef.current = getClientPairingKey(state);
        if (!state.otp_needed) {
            resetOtpSubmissionSuppression();
        }
        setShowOtpInput(state.otp_needed && !isOtpSuppressedForCurrentPairing());

        if (state.service_choice_needed && state.available_servers) {
            setAvailableServers(state.available_servers);
        }
        let permissions = parseStreams(state.streams_enabled);
        setEnableMouse(permissions.includes(StreamType.Mouse));
        setEnableKeyboard(permissions.includes(StreamType.Keyboard));
        setEnableClipboard(permissions.includes(StreamType.Clipboard));

        if (state.running) {
            if (state.start_time) {
                let startDate = new Date(state.start_time);
                let now = new Date();
                setConnectionTime(Math.floor((now.getTime() - startDate.getTime()) / 1000));
            }
        }

    }, [state]);

    function registerConnectionListeners(subscribe: (type: EventType, noData: boolean, callback: Parameters<typeof listenGeneralEvent>[2]) => void) {
            // Emitted while the client is attempting/retrying the connection
            // (initial connect or reconnect) before Connected fires. Surfaces
            // an explicit "connecting" status instead of deriving it.
            subscribe(EventType.Connecting, false, () => {
                setIsConnecting(true);
            });

            subscribe(EventType.Connected, false, (event) => {
                const newlyConnected = !connectedRef.current;
                connectedRef.current = true;
                let res = event.data as ClientConnectionInfo;
                // The address in use goes to the status area, never into the
                // settings fields: those belong to the user.
                setCurrentConnection(res);
                setIsConnected(true);
                setIsConnecting(false);
                switchTrayIcon(true);
                setShowOtpInput(false);
                resetOtpSubmissionSuppression();
                if (newlyConnected) addNotification('success', 'Connected', `${res.host}:${res.port}`);
            });

            subscribe(EventType.Disconnected, false, () => {
                const wasConnected = connectedRef.current;
                connectedRef.current = false;
                setIsConnected(false);
                setIsConnecting(false);
                switchTrayIcon(false);
                setConnectionTime(0);
                // setDataUsage(0);
                setControlStatus('none'); //TODO: Implement in backend
                setShowOtpInput(false);
                resetOtpSubmissionSuppression();
                if (wasConnected) addNotification('warning', 'Disconnected');
            });

            subscribe(EventType.ServerChoiceNeeded, false, (event) => {
                console.log('Server choice needed event received', event);
                let res = event.data as ServerChoice;
                if (res && res.servers && res.servers.length > 0) {
                    setAvailableServers(res.servers);
                    setShowServerChoice(true);
                }

            });

            subscribe(EventType.OtpNeeded, false, () => {
                if (!isOtpSuppressedForCurrentPairing()) {
                    setShowOtpInput(true);
                }
            });

            subscribe(EventType.ServiceError, false, (event) => {
                let res = event.data as ServiceError;
                if (!res) return;
                if (res.service_name.toLowerCase() !== 'client') return;
                if (res.reason === 'input_permission_denied') {
                    addNotification('error', 'Remote control not allowed', `${res.error}. Connect again to be asked again.`, 10000);
                    return;
                }
                addNotification('error', 'Connection Error', res.error || 'An unknown error occurred during connection');
            });

            // Wayland: the system asks once whether this computer may be
            // controlled; the answer is remembered across restarts.
            subscribe(EventType.InputConsent, false, (event) => {
                const info = event.data as InputConsent | undefined;
                if (!info) return;
                if (info.state === 'pending') {
                    addNotification('info', 'Allow remote control', 'Accept the system dialog on this computer (first time only).', 15000);
                } else if (info.state === 'granted') {
                    addNotification('success', 'Remote control allowed');
                }
            });

            // The stored CA cert no longer verifies (server regenerated its
            // CA). The daemon already deleted the cached copy and reset the
            // pairing state; we just surface a clear message so the user
            // knows to restart and re-enter a fresh OTP.
            subscribe(EventType.CertificateStale, false, (event) => {
                addNotification(
                    'warning',
                    'Server changed its certificate',
                    event.message || 'Restart the client and re-pair with a fresh OTP.'
                );
            });
    }

    const resetStoppedState = () => {
        runningRef.current = false;
        connectedRef.current = false;
        setIsRunning(false);
        setIsConnecting(false);
        setIsConnected(false);
        switchTrayIcon(false);
        setConnectionTime(0);
        setShowOtpInput(false);
        resetOtpSubmissionSuppression();
        setAvailableServers(null);
        setShowServerChoice(false);
        setControlStatus('none');
        setRunningPending(false);
        setPendingForceStop(false);
        onStatusChange(false);
    };

    useEffect(() => {
        let cancelled = false;
        const generation = ++lifecycleGeneration.current;
        const unlisteners: (() => void)[] = [];
        const registrations: Promise<void>[] = [];
        lifecycleReadyRef.current = false;
        setLifecycleReady(false);
        const active = () => !cancelled && lifecycleGeneration.current === generation;
        const register = (promise: Promise<() => void>) => {
            registrations.push(promise.then(unlisten => {
                if (!active()) unlisten();
                else unlisteners.push(unlisten);
            }));
        };
        const command = (type: EventType, cmd: CommandType, callback: Parameters<typeof listenCommand>[2]) => {
            register(listenCommand(type, cmd, (event, received) => {
                if (active()) callback(event, received);
            }));
        };
        // Connection/pairing events may precede the start command's success.
        registerConnectionListeners((type, noData, callback) => {
            register(listenGeneralEvent(type, noData, event => {
                if (active() && pendingOperation.current !== 'stop' && (runningRef.current || pendingOperation.current === 'start')) callback(event);
            }));
        });
        command(EventType.CommandSuccess, CommandType.StartClient, event => {
            const res = event.data?.result;
            const session = typeof res?.start_time === 'string' && res.start_time ? res.start_time : undefined;
            const first = session ? !seenStarts.current.has(session) : pendingOperation.current === 'start';
            if (session) seenStarts.current.add(session);
            if (pendingOperation.current === 'stop' || cancelledStart.current || (!first && !runningRef.current)) return;
            runningRef.current = true;
            setIsRunning(true);
            onStatusChange(true);
            if (pendingOperation.current === 'start') {
                pendingOperation.current = null;
                setRunningPending(false);
            }
            if (res) {
                const permissions = parseStreams(res.enabled_streams);
                setEnableMouse(permissions.includes(StreamType.Mouse));
                setEnableKeyboard(permissions.includes(StreamType.Keyboard));
                setEnableClipboard(permissions.includes(StreamType.Clipboard));
                if (first) addNotification('success', 'Started');
            }
        });
        command(EventType.CommandError, CommandType.StartClient, event => {
            if (pendingOperation.current !== 'start') return;
            pendingOperation.current = null;
            addNotification('error', 'Connection Failed', event.data?.error || 'Unknown error');
            resetStoppedState();
        });
        command(EventType.CommandSuccess, CommandType.StopClient, () => {
            if (!runningRef.current && pendingOperation.current !== 'stop') return;
            pendingOperation.current = null;
            cancelledStart.current = true;
            resetStoppedState();
            addNotification('info', 'Stopped');
        });
        command(EventType.CommandError, CommandType.StopClient, event => {
            if (pendingOperation.current !== 'stop') return;
            pendingOperation.current = null;
            cancelledStart.current = false;
            setRunningPending(false);
            setPendingForceStop(false);
            addNotification('error', 'Failed to Stop', event.data?.error || 'Unknown error');
        });
        Promise.all(registrations).then(() => {
            if (active()) {
                lifecycleReadyRef.current = true;
                setLifecycleReady(true);
            }
        }).catch(err => {
            if (!active()) return;
            cancelled = true;
            unlisteners.forEach(unlisten => unlisten());
            addNotification('error', 'Client controls unavailable', String(err));
        });
        return () => {
            cancelled = true;
            lifecycleReadyRef.current = false;
            pendingOperation.current = null;
            unlisteners.forEach(unlisten => unlisten());
        };
    }, []);

    const sendOperation = (operation: 'start' | 'stop') => {
        if (!lifecycleReadyRef.current || pendingOperation.current === 'stop') return;
        if (operation === 'start' && pendingOperation.current) return;
        // Stop deliberately supersedes a pending start (OTP cancellation/force stop).
        const sequence = ++operationSequence.current;
        const generation = lifecycleGeneration.current;
        pendingOperation.current = operation;
        cancelledStart.current = operation === 'stop';
        setRunningPending(true);
        setPendingForceStop(operation === 'stop');
        if (operation === 'start') {
            resetOtpSubmissionSuppression();
            onStatusChange(true);
        }
        const send = operation === 'start' ? startClient : stopClient;
        send().catch(err => {
            if (!lifecycleReadyRef.current || lifecycleGeneration.current !== generation || operationSequence.current !== sequence || pendingOperation.current !== operation) return;
            pendingOperation.current = null;
            addNotification('error', operation === 'start' ? 'Connection Failed' : 'Failed to Stop', String(err));
            if (operation === 'start') resetStoppedState();
            else {
                cancelledStart.current = false;
                setRunningPending(false);
                setPendingForceStop(false);
            }
        });
    };
    const handleStopClient = () => sendOperation('stop');
    const handleToggleClient = () => sendOperation(runningRef.current ? 'stop' : 'start');

    const handleOtpSubmit = (otp: string) => {
        listenCommand(EventType.CommandSuccess, CommandType.SetOtp, (event) => {
            console.log(`OTP accepted`, event);
            markOtpSubmittedForCurrentPairing();
            setShowOtpInput(false);
            addNotification('success', 'OTP Accepted');

            listeners.removeListener('otp-success');
            listeners.removeListener('otp-error');
        }).then(unlisten => {
            listeners.addListenerOnce('otp-success', unlisten);
        });

        listenCommand(EventType.CommandError, CommandType.SetOtp, (event) => {
            console.error(`OTP rejected`, event);
            addNotification('error', 'OTP Rejected', event.data?.error || 'Unknown error');
            setShowOtpInput(false);
            resetOtpSubmissionSuppression();
            listeners.removeListener('otp-error');
            listeners.removeListener('otp-success');
            handleStopClient(); // Stop the client since OTP failed
        }).then(unlisten => {
            listeners.addListenerOnce('otp-error', unlisten);
        });

        setOtp(otp)
            .catch((err) => {
                console.error('Error sending OTP:', err);
                addNotification('error', 'OTP Submission Failed', err.message || 'Unknown error');
            });
    };

    const handleCancelOtp = () => {
        setShowOtpInput(false);
        resetOtpSubmissionSuppression();
        addNotification('info', 'Authentication Cancelled', 'OTP input was cancelled');
        handleStopClient(); // Stop the client since OTP was cancelled
    };

    const handleServerSelect = (serverUid: string) => {
        // Gate: if a *different* server is already saved, confirm the switch
        // first — switching forgets the previous server's trust material and
        // forces a fresh OTP re-pairing. First connect or re-selecting the
        // same server proceeds directly (unchanged behaviour).
        if (currentConnection?.uid && serverUid !== currentConnection.uid) {
            setPendingSwitchUid(serverUid);
            return;
        }
        confirmServerSelect(serverUid);
    };

    const confirmServerSelect = (serverUid: string) => {
        resetOtpSubmissionSuppression();
        // Set up listeners for the command response
        listenCommand(EventType.CommandSuccess, CommandType.ChooseServer, () => {
            addNotification('success', 'Server Selected');
            setShowServerChoice(false);
            setAvailableServers(null);
            listeners.removeListener('server-select-success');
            listeners.removeListener('server-select-error');
        }).then(unlisten => {
            listeners.addListenerOnce('server-select-success', unlisten);
        });

        listenCommand(EventType.CommandError, CommandType.ChooseServer, (err) => {
            console.error('Server selection error:', err);
            addNotification('error', 'Server Selection Failed', err.data?.error || 'Failed to choose selected server');
            // Don't close the panel on error, allow user to try again
            listeners.removeListener('server-select-error');
            listeners.removeListener('server-select-success');
        }).then(unlisten => {
            listeners.addListenerOnce('server-select-error', unlisten);
        });

        chooseServer(serverUid)
            .catch((err) => {
                console.error('Error choosing server:', err);
                addNotification('error', 'Server Selection Failed', err.message || 'Unknown error');
            });
    };

    const handleCancelServerSelection = () => {
        setShowServerChoice(false);
        setAvailableServers(null);
        addNotification('info', 'Selection Cancelled', 'Server selection was cancelled');
        handleStopClient(); // Stop the client since server selection was cancelled
    };

    const handleSaveOptions = (hostValue: string, hostnameValue: string, portValue: string, sslEnabledValue: boolean, autoReconnectValue: boolean, save_feedback: boolean = true) => {

        if (save_feedback) {
            listenCommand(EventType.CommandSuccess, CommandType.SetClientConfig, (event) => {
                console.log(`Client config saved successfully`, event);
                addNotification('success', 'Options Saved');
                listeners.removeListener('save-client-config-success');
            }).then(unlisten => {
                listeners.addListenerOnce('save-client-config-success', unlisten);
            });
        }

        listenCommand(EventType.CommandError, CommandType.SetClientConfig, (event) => {
            console.error(`Error saving client config: ${event.message}`);
            addNotification('error', 'Save Failed', event.data?.error || 'Unknown error');
            listeners.removeListener('save-client-config-error');
        }).then(unlisten => {
            listeners.addListenerOnce('save-client-config-error', unlisten);
        });

        saveClientConfig(hostValue, hostnameValue, Number(portValue), sslEnabledValue, autoReconnectValue)
            .catch((err) => {
                console.error('Error saving client config:', err);
                addNotification('error', 'Save Failed', err.message || 'Unknown error');
            });
    };

    const scheduleOptionsSave = (hostValue: string, hostnameValue: string, portValue: string, sslEnabledValue: boolean, autoReconnectValue: boolean, save_feedback: boolean = true) => {
        // Clear existing timeout
        if (saveOptionsTimeoutRef.current) {
            clearTimeout(saveOptionsTimeoutRef.current);
        }

        // Schedule new save after inactivity
        saveOptionsTimeoutRef.current = setTimeout(() => {
            handleSaveOptions(hostValue, hostnameValue, portValue, sslEnabledValue, autoReconnectValue, save_feedback);
        }, 100);
    };

    const formatTime = (seconds: number) => {
        const hours = Math.floor(seconds / 3600);
        const minutes = Math.floor((seconds % 3600) / 60);
        const secs = seconds % 60;
        return `${hours}:${minutes.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
    };

    const securityInfo = isConnected
        ? (currentConnection?.security_info ?? state.security_info)
        : state.security_info;
    const securityAvailable = isConnected && securityInfo?.mutual_tls_available === true;
    const showConnectedServerDetails = isConnected && Boolean(currentConnection?.security_info);
    const serverCa = showConnectedServerDetails ? securityInfo?.server_ca : undefined;
    const clientCertificate = securityInfo?.client_certificate;
    const hasCertificateDetails = Boolean(
        securityInfo && (
            clientCertificate?.present ||
            securityInfo.private_key_present ||
            (showConnectedServerDetails && serverCa?.present)
        )
    );

    const formatSecurityDate = (value?: string) => {
        if (!value) return 'Unknown';
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return 'Unknown';
        return new Intl.DateTimeFormat(undefined, {
            year: 'numeric',
            month: 'short',
            day: '2-digit',
        }).format(date);
    };

    const formatPublicKey = (algorithm?: string, size?: number | null) => {
        if (!algorithm) return 'Unknown key';
        return size ? `${algorithm} ${size}` : algorithm;
    };

    // const formatData = (mb: number) => {
    //   if (mb >= 1024) {
    //     return `${(mb / 1024).toFixed(2)} GB`;
    //   }
    //   return `${mb.toFixed(0)} MB`;
    // };

    return (
        <div className="space-y-5">
            {/* Power Button */}
            <PowerButton
                status={
                    runningPending ? 'pending' :
                        isConnected ? 'running' :
                            (isConnecting || isRunning) ? 'connecting' :
                                'stopped'
                }
                onClick={handleToggleClient}
                disabled={!lifecycleReady}
                onForceStop={handleStopClient}
                pendingForceStop={pendingForceStop}
                uid={state.uid}
                stoppedLabel="Disconnected"
                runningLabel="Connected"
                connectingLabel="Connecting"
            />

            {/* Inline Notifications */}
            <InlineNotification notifications={notifications}/>

            {/* OTP Input */}
            <OtpInputPanel
                isVisible={showOtpInput}
                onSubmit={handleOtpSubmit}
                onCancel={handleCancelOtp}
            />

            <ServerSelectionPanel
                serverChoice={availableServers}
                onServerSelect={handleServerSelect}
                isVisible={showServerChoice}
                onCancel={handleCancelServerSelection}
            />

            {/* Switch-server confirmation */}
            {pendingSwitchUid !== null && (
                <motion.div
                    initial={{opacity: 0, y: -8}}
                    animate={{opacity: 1, y: 0}}
                    exit={{opacity: 0, y: -8}}
                    className="p-4 rounded-lg border backdrop-blur-sm space-y-3"
                    style={{
                        backgroundColor: 'var(--app-surface)',
                        borderColor: 'var(--app-border)',
                    }}
                >
                    <div className="text-sm" style={{color: 'var(--app-text)'}}>
                        Switching to a new server — you'll need to re-pair with a
                        new one-time code (OTP); the previous server
                        {currentConnection?.hostname || currentConnection?.host
                            ? ` (${currentConnection.hostname || currentConnection.host})`
                            : ''}{' '}
                        will be forgotten.
                    </div>
                    <div className="flex items-center gap-2">
                        <motion.button
                            whileHover={{scale: 1.02}}
                            whileTap={{scale: 0.98}}
                            className="px-3 py-2 rounded-md text-sm font-medium"
                            style={{
                                backgroundColor: 'var(--app-accent)',
                                color: 'var(--app-accent-contrast)',
                            }}
                            onClick={() => {
                                const uid = pendingSwitchUid;
                                setPendingSwitchUid(null);
                                confirmServerSelect(uid);
                            }}
                        >
                            Switch server
                        </motion.button>
                        <motion.button
                            whileHover={{scale: 1.02}}
                            whileTap={{scale: 0.98}}
                            className="px-3 py-2 rounded-md text-sm font-medium border"
                            style={{
                                borderColor: 'var(--app-border)',
                                color: 'var(--app-text)',
                            }}
                            onClick={() => setPendingSwitchUid(null)}
                        >
                            Cancel
                        </motion.button>
                    </div>
                </motion.div>
            )}

            {/* Disconnected Status Info */}
            {/* {!isConnected && !showOtpInput && host && port && ( */}
            {!isConnected && !showOtpInput && (
                <motion.div
                    initial={{opacity: 0}}
                    animate={{opacity: 1}}
                    transition={{delay: 0.2}}
                    className="space-y-2"
                >
                    {/* Client Hostname */}
                    {clientHostname && !showOtpInput && (
                        <motion.div
                            whileHover={{scale: 1.02}}
                            className="flex items-center gap-3 p-4 rounded-lg border backdrop-blur-sm"
                            style={{
                                backgroundColor: 'var(--app-card-bg)',
                                borderColor: 'var(--app-card-border)'
                            }}
                        >
                            <div className="w-10 h-10 rounded-lg flex items-center justify-center flex-shrink-0"
                                 style={{backgroundColor: 'var(--app-bg-tertiary)'}}>
                                <User size={20} style={{color: 'var(--app-primary)'}}/>
                            </div>
                            <div className="flex-1 min-w-0 flex items-center gap-2">
                                <div className="flex-1 min-w-0">
                                    <div
                                        className="text-sm font-bold overflow-hidden"
                                        style={{
                                            color: 'var(--app-text-primary)',
                                            whiteSpace: 'nowrap',
                                            textOverflow: 'ellipsis',
                                            overflow: 'hidden'
                                        }}
                                        title={clientHostname}
                                    >
                                        {clientHostname}
                                    </div>
                                    <div className="text-xs" style={{color: 'var(--app-text-muted)'}}>Your Hostname</div>
                                </div>
                                <NetworkAddressesPopover title="Network addresses" entries={networkAddresses}/>
                            </div>
                        </motion.div>
                    )}

                    {/* <motion.div
            whileHover={{ scale: 1.02 }}
            className="flex items-center gap-3 p-4 rounded-lg border backdrop-blur-sm"
            style={{ 
              backgroundColor: 'var(--app-card-bg)',
              borderColor: 'var(--app-card-border)'
            }}
          >
            <div className="w-10 h-10 rounded-lg flex items-center justify-center" style={{ backgroundColor: 'var(--app-bg-tertiary)' }}>
              <Server size={20} style={{ color: 'var(--app-text-muted)' }} />
            </div>
            <div className="flex-1 grid grid-cols-2 gap-1">
              <div>
                <div className="text-sm font-bold" style={{ color: 'var(--app-text-primary)' }}>
                  {`${host || hostname}:${port}`}
                </div>
                <div className="text-xs" style={{ color: 'var(--app-text-muted)' }}>Server Address</div>
              </div>
              {currentConnection?.uid && (
                <div className="flex justify-center pt-1">
                  <CopyableBadge
                    key={currentConnection.uid}
                    fullText={currentConnection.uid}
                    displayText={abbreviateText(currentConnection.uid, 5, 4)}
                    label=""
                    titleText={`Click to copy the server Device ID: ${currentConnection.uid}`}
                  />
                </div>
              )}
            </div>
          </motion.div> */}

                    {/* <div className="flex gap-2">

            <motion.div 
              whileHover={{ scale: 1.02 }}
              className="flex-1 flex items-center gap-3 p-4 rounded-lg border backdrop-blur-sm"
              style={{ 
                backgroundColor: 'var(--app-card-bg)',
                borderColor: 'var(--app-card-border)'
              }}
            >
              <div className="w-10 h-10 rounded-lg flex items-center justify-center" style={{ backgroundColor: 'var(--app-bg-tertiary)' }}>
                <Wifi size={20} style={{ color: 'var(--app-text-muted)' }} />
              </div>
              <div className="flex-1">
                <div className="text-sm font-bold" style={{ color: 'var(--app-text-primary)' }}>
                  Ready
                </div>
                <div className="text-xs" style={{ color: 'var(--app-text-muted)' }}>Status</div>
              </div>
            </motion.div>
          </div> */}
                </motion.div>
            )}

            {/* Connection Info */}
            {isConnected && (
                <motion.div
                    initial={{opacity: 0}}
                    animate={{opacity: 1}}
                    transition={{delay: 0.2}}
                    className="space-y-2"
                >
                    <div className="flex gap-1">
                        <motion.div
                            whileHover={{scale: 1.02}}
                            className="flex-1 flex flex-col gap-1 p-4 rounded-lg border backdrop-blur-sm"
                            style={{
                                backgroundColor: 'var(--app-card-bg)',
                                borderColor: 'var(--app-card-border)'
                            }}
                        >
                            <div className="flex items-center gap-3">
                                <div className="w-10 h-10 rounded-lg flex items-center justify-center"
                                     style={{backgroundColor: 'var(--app-primary)'}}>
                                    <Wifi size={20} style={{color: 'white'}}/>
                                </div>
                                <div className="flex-1">
                                    <div className="text-sm font-bold" style={{color: 'var(--app-text-primary)'}}>
                                        {currentConnection ? `${currentConnection.host}:${currentConnection.port}` : 'Unknown'}
                                    </div>
                                    {/* Server Device ID Badge */}
                                    {currentConnection?.uid && (
                                        <div className="flex justify-center pt-1">
                                            <CopyableBadge
                                                key={currentConnection.uid}
                                                fullText={currentConnection.uid}
                                                displayText={abbreviateText(currentConnection.uid, 5, 4)}
                                                label=""
                                                titleText={`Click to copy the server Device ID: ${currentConnection.uid}`}
                                            />
                                        </div>
                                    )}
                                    {/* <div className="text-xs" style={{ color: 'var(--app-text-muted)' }}>IP Address</div> */}
                                </div>
                            </div>
                        </motion.div>

                        <motion.div
                            whileHover={{scale: 1.02}}
                            className="flex-1 flex items-center gap-3 p-4 rounded-lg border backdrop-blur-sm"
                            style={{
                                backgroundColor: 'var(--app-card-bg)',
                                borderColor: 'var(--app-card-border)'
                            }}
                        >
                            <div className="w-10 h-10 rounded-lg flex items-center justify-center"
                                 style={{backgroundColor: 'var(--app-primary)'}}>
                                <Clock size={20} style={{color: 'white'}}/>
                            </div>
                            <div className="flex-1">
                                <div className="text-sm font-bold" style={{color: 'var(--app-text-primary)'}}>
                                    {formatTime(connectionTime)}
                                </div>
                                <div className="text-xs" style={{color: 'var(--app-text-muted)'}}>Duration</div>
                            </div>
                        </motion.div>
                    </div>

                    {/* Client Hostname - Full Width
          {clientHostname && (
            <motion.div
              whileHover={{ scale: 1.02 }}
              className="flex items-center gap-3 p-4 rounded-lg border backdrop-blur-sm"
              style={{
                backgroundColor: 'var(--app-card-bg)',
                borderColor: 'var(--app-card-border)'
              }}
            >
              <div className="w-10 h-10 rounded-lg flex items-center justify-center" style={{ backgroundColor: 'var(--app-primary)' }}>
                <User size={20} style={{ color: 'white' }} />
              </div>
              <div className="flex-1">
                <div className="text-sm font-bold" style={{ color: 'var(--app-text-primary)' }}>
                  {clientHostname}
                </div>
                <div className="text-xs" style={{ color: 'var(--app-text-muted)' }}>Your Hostname</div>
              </div>
            </motion.div>
          )}*/}

                    {/* Data Usage - Full Width */}
                    {/* <motion.div
            whileHover={{ scale: 1.01 }}
            className="flex items-center gap-3 p-4 rounded-lg border backdrop-blur-sm"
            style={{ 
              backgroundColor: 'var(--app-card-bg)',
              borderColor: 'var(--app-card-border)'
            }}
          >
            <div className="w-10 h-10 rounded-lg flex items-center justify-center" style={{ backgroundColor: 'var(--app-primary)' }}>
              <Wifi size={20} style={{ color: 'white' }} />
            </div>
            <div className="flex-1">
              <div className="text-xl font-bold" style={{ color: 'var(--app-text-primary)' }}>
                {formatData(dataUsage)}
              </div>
              <div className="text-xs" style={{ color: 'var(--app-text-muted)' }}>Data Usage</div>
            </div>
          </motion.div> */}

                    {/* Control Status */}
                    {controlStatus !== 'none' && (
                        <motion.div
                            initial={{opacity: 0, scale: 0.95}}
                            animate={{opacity: 1, scale: 1}}
                            className="p-4 rounded-lg border text-center"
                            style={{
                                backgroundColor: controlStatus === 'controlled' ? 'var(--app-warning)' : 'var(--app-card-bg)',
                                borderColor: controlStatus === 'controlled' ? 'var(--app-warning)' : 'var(--app-card-border)',
                                color: controlStatus === 'controlled' ? 'white' : 'var(--app-text-primary)'
                            }}
                        >
                            <p className="font-semibold">
                                {controlStatus === 'controlled' ? '⚠️ Server is controlling this device' : 'Standing by...'}
                            </p>
                        </motion.div>
                    )}
                </motion.div>
            )}

            {/* Active Permissions Panel - Always Visible */}
            <PermissionsPanel
                enableMouse={enableMouse}
                enableKeyboard={enableKeyboard}
                enableClipboard={enableClipboard}
                setEnableMouse={setEnableMouse}
                setEnableKeyboard={setEnableKeyboard}
                setEnableClipboard={setEnableClipboard}
                addNotification={addNotification}
                listeners={listeners}
                disableAllStreams={isConnected}
            />

            {/* Settings Button
      <motion.button
        whileHover={{ scale: 1.02 }}
        whileTap={{ scale: 0.98 }}
        onClick={() => setShowOptions(!showOptions)}
        className="w-full p-3 rounded-lg transition-all duration-300 flex items-center justify-center gap-2 border-2"
        style={{
          backgroundColor: showOptions ? 'var(--app-primary)' : 'var(--app-bg-tertiary)',
          borderColor: 'var(--app-primary)',
          color: showOptions ? 'white' : 'var(--app-text-primary)'
        }}
      >
        <Settings size={20} />
        <span>Settings</span>
      </motion.button> */}

            {/* Action Buttons */}
            <div className="grid grid-cols-3 gap-2">
                <ActionButton onClick={handleToggleSecurity} clicked={showSecurity}>
                    <Shield size={20}/>
                    <span className="text-xs">Security</span>
                </ActionButton>

                <ActionButton onClick={handleToggleServers} clicked={showServers}>
                    <Server size={20}/>
                    <span className="text-xs">Servers</span>
                </ActionButton>

                <ActionButton onClick={handleToggleOptions} clicked={showOptions}>
                    <Settings size={20}/>
                    <span className="text-xs">Options</span>
                </ActionButton>
            </div>

            {/* Security Section */}
            <AnimatePresence>
                {showSecurity && (
                    <motion.div
                        initial={{opacity: 0, height: 0}}
                        animate={{opacity: 1, height: 'auto'}}
                        exit={{opacity: 0, height: 0}}
                        transition={{duration: 0.3}}
                        className="overflow-hidden"
                    >
                        <div className="space-y-4 p-4 rounded-lg border"
                             style={{
                                 backgroundColor: 'var(--app-card-bg)',
                                 borderColor: 'var(--app-card-border)'
                             }}
                        >
                            <h3 className="font-semibold flex items-center gap-2"
                                style={{color: 'var(--app-text-primary)'}}
                            >
                                <Shield size={18}/>
                                Security Settings
                            </h3>

                            {/*
                              * Encryption is forced by the server (mutual TLS +
                              * per-client certificate): the client can no longer
                              * choose an insecure connection, so this is a read-only
                              * status indicator rather than a toggle.
                              */}
                            <div className="space-y-3">
                                <div className="flex items-center gap-2">
                                    {securityAvailable ? (
                                        <Lock size={18} style={{color: 'var(--app-success, #22c55e)'}}/>
                                    ) : (
                                        <ShieldAlert size={18} style={{color: 'var(--app-warning, #f59e0b)'}}/>
                                    )}
                                    <span style={{color: 'var(--app-text-primary)'}}>
                                        {securityAvailable
                                            ? 'End-to-end encrypted'
                                            : 'Encryption unavailable'}
                                    </span>
                                </div>
                                {/* <p className="text-xs" style={{color: 'var(--app-text-secondary)'}}>
                                    Per-client certificate, paired via one-time code (OTP).
                                </p> */}

                                {!hasCertificateDetails && (
                                    <div className="p-3 rounded-lg border text-xs"
                                         style={{
                                             backgroundColor: 'var(--app-bg-secondary)',
                                             borderColor: 'var(--app-card-border)',
                                             color: 'var(--app-text-secondary)'
                                         }}
                                    >
                                        No certificate details available yet. Pair with OTP to create client credentials.
                                    </div>
                                )}

                                {hasCertificateDetails && (
                                    <div className="space-y-2">
                                        {showConnectedServerDetails && (
                                            <div className="flex items-center justify-between gap-3 text-xs">
                                                <div style={{color: 'var(--app-text-muted)'}}>Server CA</div>
                                                <div className="flex min-w-0 items-center gap-2">
                                                    {serverCa?.sha256_fingerprint ? (
                                                        <CopyableBadge
                                                            fullText={serverCa.sha256_fingerprint}
                                                            displayText={abbreviateText(serverCa.sha256_fingerprint, 10, 8)}
                                                            label="SHA-256"
                                                            titleText={`Click to copy Server CA fingerprint: ${serverCa.sha256_fingerprint}`}
                                                            className="max-w-full"
                                                        />
                                                    ) : (
                                                        <span style={{color: 'var(--app-text-secondary)'}}>
                                                            {serverCa?.present ? 'Present' : 'Missing'}
                                                        </span>
                                                    )}
                                                </div>
                                            </div>
                                        )}

                                        <div className="flex items-center justify-between gap-3 text-xs">
                                            <div style={{color: 'var(--app-text-muted)'}}>Client identity</div>
                                            <div className="min-w-0 text-right" style={{color: 'var(--app-text-secondary)'}}>
                                                <div className="truncate" title={clientCertificate?.subject_common_name || undefined}>
                                                    {clientCertificate?.subject_common_name || 'Not paired'}
                                                </div>
                                                {clientCertificate?.present && (
                                                    <div style={{color: 'var(--app-text-muted)'}}>
                                                        {formatPublicKey(
                                                            clientCertificate.public_key_algorithm,
                                                            clientCertificate.public_key_size,
                                                        )}
                                                    </div>
                                                )}
                                            </div>
                                        </div>

                                        <div className="flex items-center justify-between gap-3 text-xs">
                                            <div style={{color: 'var(--app-text-muted)'}}>Private key</div>
                                            <div style={{color: securityInfo?.private_key_present ? 'var(--app-success, #22c55e)' : 'var(--app-warning, #f59e0b)'}}>
                                                {securityInfo?.private_key_present ? 'Present locally' : 'Missing'}
                                            </div>
                                        </div>

                                        <div className="flex items-center justify-between gap-3 text-xs">
                                            <div style={{color: 'var(--app-text-muted)'}}>Valid until</div>
                                            <div style={{color: clientCertificate?.expired ? 'var(--app-warning, #f59e0b)' : 'var(--app-text-secondary)'}}>
                                                {clientCertificate?.present
                                                    ? `${formatSecurityDate(clientCertificate.valid_until)}${clientCertificate.expired ? ' (expired)' : ''}`
                                                    : 'Unknown'}
                                            </div>
                                        </div>

                                        {showConnectedServerDetails && (
                                            <div className="flex items-center justify-between gap-3 text-xs">
                                                <div style={{color: 'var(--app-text-muted)'}}>Issued by</div>
                                                <div className="truncate text-right" style={{color: 'var(--app-text-secondary)'}} title={clientCertificate?.issuer_common_name || undefined}>
                                                    {clientCertificate?.issuer_common_name || 'Unknown'}
                                                </div>
                                            </div>
                                        )}

                                        {clientCertificate?.sha256_fingerprint && (
                                            <div className="flex items-center justify-between gap-3 text-xs">
                                                <div style={{color: 'var(--app-text-muted)'}}>Client cert</div>
                                                <CopyableBadge
                                                    fullText={clientCertificate.sha256_fingerprint}
                                                    displayText={abbreviateText(clientCertificate.sha256_fingerprint, 10, 8)}
                                                    label="SHA-256"
                                                    titleText={`Click to copy Client certificate fingerprint: ${clientCertificate.sha256_fingerprint}`}
                                                    className="max-w-full"
                                                />
                                            </div>
                                        )}
                                    </div>
                                )}
                            </div>
                        </div>
                    </motion.div>
                )}
            </AnimatePresence>

            {/* Paired Servers Panel */}
            <AnimatePresence>
                {showServers && (
                    <motion.div
                        initial={{opacity: 0, height: 0}}
                        animate={{opacity: 1, height: 'auto'}}
                        exit={{opacity: 0, height: 0}}
                        transition={{duration: 0.3}}
                        className="overflow-hidden"
                    >
                        <div className="space-y-4 p-4 rounded-lg border"
                             style={{
                                 backgroundColor: 'var(--app-card-bg)',
                                 borderColor: 'var(--app-card-border)'
                             }}
                        >
                            <h3 className="font-semibold flex items-center gap-2"
                                style={{color: 'var(--app-text-primary)'}}
                            >
                                <Server size={18}/>
                                Paired Servers
                            </h3>
                            <PairedServersPanel
                                onError={(message, detail) => addNotification('error', message, detail)}
                            />
                        </div>
                    </motion.div>
                )}
            </AnimatePresence>

            {/* Options Panel */}
            <AnimatePresence>
                {showOptions && (
                    <motion.div
                        initial={{opacity: 0, height: 0}}
                        animate={{opacity: 1, height: 'auto'}}
                        exit={{opacity: 0, height: 0}}
                        transition={{duration: 0.3}}
                        className="overflow-hidden"
                    >
                        <div className="space-y-4 p-4 rounded-lg border"
                             style={{
                                 backgroundColor: 'var(--app-card-bg)',
                                 borderColor: 'var(--app-card-border)'
                             }}
                        >
                            <h3 className="font-semibold flex items-center gap-2"
                                style={{color: 'var(--app-text-primary)'}}
                            >
                                <Settings size={18}/>
                                Client Settings
                            </h3>

                            <AnimatePresence mode="wait">
                                {((host === '' && hostname === '') || port === '') && (
                                    <motion.div
                                        initial={{opacity: 0, height: 0, scale: 0.95}}
                                        animate={{opacity: 1, height: 'auto', scale: 1}}
                                        exit={{opacity: 0, height: 0, scale: 0.95}}
                                        transition={{duration: 0.2, ease: "easeOut"}}
                                        className="flex items-start gap-3 p-3 rounded-lg border overflow-hidden"
                                        style={{
                                            backgroundColor: 'var(--app-bg-secondary)',
                                            borderColor: 'var(--app-primary)',
                                            borderWidth: '1px'
                                        }}
                                    >
                                        <Info size={18}
                                              style={{color: 'var(--app-primary)', marginTop: '2px', flexShrink: 0}}/>
                                        <p className="text-xs leading-relaxed"
                                           style={{color: 'var(--app-text-secondary)'}}>
                                            <strong style={{color: 'var(--app-text-primary)'}}>Auto-discovery
                                                enabled:</strong> Host and port are optional. Leave them empty to
                                            automatically connect to available servers on your network.
                                        </p>
                                    </motion.div>
                                )}
                            </AnimatePresence>

                            <div>
                                <label className="block mb-2 font-semibold"
                                       style={{color: 'var(--app-text-primary)'}}
                                >
                                    Host
                                    <span className="ml-2 text-xs font-normal"
                                          style={{color: 'var(--app-text-muted)'}}>(optional)</span>
                                </label>
                                <input
                                    type="text"
                                    placeholder="Auto-detect"
                                    value={host || hostname}
                                    onChange={(e) => {
                                        const newHost = e.target.value;
                                        resetOtpSubmissionSuppression();
                                        if (newHost === '') {
                                            console.log('Clearing host and hostname');
                                            setHost(newHost);
                                            setHostname(newHost);
                                        }

                                        let is_ip = isValidIpAddress(newHost);
                                        if (!is_ip && newHost !== hostname) {
                                            setHostname(newHost);
                                            setHost('');
                                            scheduleOptionsSave('', newHost, port, true, autoReconnect, false);
                                        } else if (newHost !== host) {
                                            setHostname('');
                                            setHost(newHost);
                                            scheduleOptionsSave(newHost, '', port, true, autoReconnect, false);
                                        }
                                    }}
                                    className="app-input"
                                    disabled={isRunning}
                                />
                            </div>

                            <div>
                                <label className="block mb-2 font-semibold"
                                       style={{color: 'var(--app-text-primary)'}}
                                >
                                    Port
                                    <span className="ml-2 text-xs font-normal"
                                          style={{color: 'var(--app-text-muted)'}}>(optional)</span>
                                </label>
                                <input
                                    type="text"
                                    placeholder="Auto-detect"
                                    value={port}
                                    onChange={(e) => {
                                        const newPort = e.target.value;
                                        if (newPort !== '' && !/^\d*$/.test(newPort)) {
                                            return; // Only allow numeric input
                                        }
                                        resetOtpSubmissionSuppression();
                                        setPort(newPort);
                                        scheduleOptionsSave(host, hostname, newPort, true, autoReconnect, false);
                                    }}
                                    className="app-input"
                                    disabled={isRunning}
                                />
                            </div>

                            {/* <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <label className="flex items-center gap-2"
                    style={{ color: 'var(--app-text-primary)' }}
                    title="Automatically start the client when the application launches"
                  >
                    <span>Start automatically</span>
                  </label>
                  <Switch
                    id="autoConnect"
                    checked={autoConnect}
                    onCheckedChange={(checked) => {
                      setAutoConnect(checked);
                    }}
                    disabled={true} // Feature not implemented yet
                  />
                </div>
              </div> */}

                            <div className="space-y-3">
                                <div className="flex items-center justify-between">
                                    <label className="flex items-center gap-2"
                                           style={{color: 'var(--app-text-primary)'}}
                                           title="Automatically attempt to reconnect if the connection is lost"
                                    >
                                        <span>Auto-reconnect</span>
                                    </label>
                                    <Switch
                                        id="autoReconnect"
                                        checked={autoReconnect}
                                        onCheckedChange={(checked) => {
                                            setAutoReconnect(checked);
                                            handleSaveOptions(host, hostname, port, true, checked, false);
                                        }}
                                    />
                                </div>
                            </div>
                        </div>
                    </motion.div>
                )}
            </AnimatePresence>
        </div>
    );
}
