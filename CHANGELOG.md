# Changelog

## [1.7.0](https://github.com/fizzi01/Perpetua/compare/v1.6.0...v1.7.0) (2026-12-11)


### Features

* **client:** choose the server at runtime and take its identity from the certificate ([036841b](https://github.com/fizzi01/Perpetua/commit/036841b64ed2cd800b7e37dc0bc8a088e830d120))
* **gui:** enhance tray with status ([4f6f4f8](https://github.com/fizzi01/Perpetua/commit/4f6f4f894f2ea305cfb0453d911fa3d3c184be40))
* **gui:** implement logs window with clipboard functionality and refactor log handling ([3a1708e](https://github.com/fizzi01/Perpetua/commit/3a1708ed1f0a97fe66933cb03cb8404d9ea3b69a))
* **gui:** show device ids, paired servers and minimal security views ([036841b](https://github.com/fizzi01/Perpetua/commit/036841b64ed2cd800b7e37dc0bc8a088e830d120))
* implement comprehensive network interface handling and enhance server connection ([#95](https://github.com/fizzi01/Perpetua/issues/95)) ([3a1708e](https://github.com/fizzi01/Perpetua/commit/3a1708ed1f0a97fe66933cb03cb8404d9ea3b69a))
* **layout:** improve monitor layout handling ([#109](https://github.com/fizzi01/Perpetua/issues/109)) ([f5ee6d8](https://github.com/fizzi01/Perpetua/commit/f5ee6d8b2108cf01c252f171563855776c0c1ed9))
* **network:** one data port with a channel preamble, serving sessions and pairing ([036841b](https://github.com/fizzi01/Perpetua/commit/036841b64ed2cd800b7e37dc0bc8a088e830d120))
* **security:** per-device identities with pinned certificates and CPace pairing ([#106](https://github.com/fizzi01/Perpetua/issues/106)) ([036841b](https://github.com/fizzi01/Perpetua/commit/036841b64ed2cd800b7e37dc0bc8a088e830d120))
* **server:** identify and manage clients by device id only ([036841b](https://github.com/fizzi01/Perpetua/commit/036841b64ed2cd800b7e37dc0bc8a088e830d120))


### Bug Fixes

* **certificates:** enhance certificate generation with hostname sanitization and clearer errors ([a2dcbc4](https://github.com/fizzi01/Perpetua/commit/a2dcbc459a063da4981fa0d1af2258cdba0d6ede))
* **client:** improve pairing logic ([4f6f4f8](https://github.com/fizzi01/Perpetua/commit/4f6f4f894f2ea305cfb0453d911fa3d3c184be40))
* **clipboard:** a client's copy reaches the other clients ([#115](https://github.com/fizzi01/Perpetua/issues/115)) ([468496d](https://github.com/fizzi01/Perpetua/commit/468496db165a0a710d56030e23089c285443172e))
* **connection:** a peer that stops reading or goes silent no longer stalls the server ([#116](https://github.com/fizzi01/Perpetua/issues/116)) ([8222054](https://github.com/fizzi01/Perpetua/commit/8222054d0286412a5a607d3c088171956b96dd1f))
* **daemon:** avoid IPC channel errors ([b80e4fe](https://github.com/fizzi01/Perpetua/commit/b80e4feaaaab7443e42c86adb3e02df04d017d10))
* enhance network configuration and address handling ([#96](https://github.com/fizzi01/Perpetua/issues/96)) ([4f6f4f8](https://github.com/fizzi01/Perpetua/commit/4f6f4f894f2ea305cfb0453d911fa3d3c184be40))
* **gui, daemon:** improve service choice handling and user-facing error reporting ([a2dcbc4](https://github.com/fizzi01/Perpetua/commit/a2dcbc459a063da4981fa0d1af2258cdba0d6ede))
* **gui:** enhance scrollbar styling ([3961ad6](https://github.com/fizzi01/Perpetua/commit/3961ad69ce506acb4e0bb7f8dbafca7519d2c5f7))
* **gui:** improve layout editor ([#89](https://github.com/fizzi01/Perpetua/issues/89)) ([3961ad6](https://github.com/fizzi01/Perpetua/commit/3961ad69ce506acb4e0bb7f8dbafca7519d2c5f7))
* **gui:** improve lines selection in log view ([3961ad6](https://github.com/fizzi01/Perpetua/commit/3961ad69ce506acb4e0bb7f8dbafca7519d2c5f7))
* **gui:** improve OTP handling ([#91](https://github.com/fizzi01/Perpetua/issues/91)) ([a2dcbc4](https://github.com/fizzi01/Perpetua/commit/a2dcbc459a063da4981fa0d1af2258cdba0d6ede))
* **gui:** improve service lifecycle management and notification handling ([4f6f4f8](https://github.com/fizzi01/Perpetua/commit/4f6f4f894f2ea305cfb0453d911fa3d3c184be40))
* **gui:** update log window handling ([4f6f4f8](https://github.com/fizzi01/Perpetua/commit/4f6f4f894f2ea305cfb0453d911fa3d3c184be40))
* **input, wayland:** libei input through the XDG portals, consent asked once ([#103](https://github.com/fizzi01/Perpetua/issues/103)) ([625ec51](https://github.com/fizzi01/Perpetua/commit/625ec51dc530df546b613e180e49bd764c8b08f7))
* **input,macOS:** improve mouse emulation ([#92](https://github.com/fizzi01/Perpetua/issues/92)) ([21a06ff](https://github.com/fizzi01/Perpetua/commit/21a06ff4d7b9c96c6d8c5a3237ea6938b44f573d))
* **input:** fix cursor clamping and edge routing regressions ([21a06ff](https://github.com/fizzi01/Perpetua/commit/21a06ff4d7b9c96c6d8c5a3237ea6938b44f573d))
* **input:** improve cursor crossing and input handling ([#88](https://github.com/fizzi01/Perpetua/issues/88)) ([9ea986e](https://github.com/fizzi01/Perpetua/commit/9ea986e5f4624c93466840c9c171c3f1cbe39fd2))
* **ipc:** put the frame length first so a 0x0A in it can't look like the trailer ([#102](https://github.com/fizzi01/Perpetua/issues/102)) ([e972b42](https://github.com/fizzi01/Perpetua/commit/e972b42d2074968e8406b5af29eb1c051ef324fe))
* **keyboard:** keys no longer stay pressed on the client ([#126](https://github.com/fizzi01/Perpetua/issues/126)) ([8353cfe](https://github.com/fizzi01/Perpetua/commit/8353cfe7b284f30e246f320735c9cb50d9d47d2d))
* **mouse, macos:** improved edge crossing ([#127](https://github.com/fizzi01/Perpetua/issues/127)) ([b9aff93](https://github.com/fizzi01/Perpetua/commit/b9aff939f0673a2b5cc91517f1cbe543abc806ad))
* **network:** server command stream hears every client ([#110](https://github.com/fizzi01/Perpetua/issues/110)) ([54e06b0](https://github.com/fizzi01/Perpetua/commit/54e06b0d3af1967d419a48c07eb4e4afa4b6a6e8))
* **packaging:** AppStream metainfo is found and validated ([#117](https://github.com/fizzi01/Perpetua/issues/117)) ([b8ffdf1](https://github.com/fizzi01/Perpetua/commit/b8ffdf19a5786f3dd5448ae1317dfb5b57d78fa3))
* **packaging:** drop liboeffis, only libei is needed ([#104](https://github.com/fizzi01/Perpetua/issues/104)) ([aa54ecc](https://github.com/fizzi01/Perpetua/commit/aa54ecc6302d4c1b00d87707715d6017eb4390bb))
* **pairing:** a client turned server is listed among the servers ([#118](https://github.com/fizzi01/Perpetua/issues/118)) ([666ee0a](https://github.com/fizzi01/Perpetua/commit/666ee0a6919a5d2fd3956bb8144e4107416ac0ce))
* **pairing:** a reused OTP reports its remaining time to the GUI ([#123](https://github.com/fizzi01/Perpetua/issues/123)) ([f3459fa](https://github.com/fizzi01/Perpetua/commit/f3459fa700228121e116b5ec6c4d6717198a754b))
* **pairing:** re-pair a client removed on the server ([#107](https://github.com/fizzi01/Perpetua/issues/107)) ([b80e4fe](https://github.com/fizzi01/Perpetua/commit/b80e4feaaaab7443e42c86adb3e02df04d017d10))
* **windows:** don't forward the synthetic LCtrl sent with AltGr ([#98](https://github.com/fizzi01/Perpetua/issues/98)) ([e501e80](https://github.com/fizzi01/Perpetua/commit/e501e80031baabbc5a60e381ad3c7e29f3dae0e6))


### Documentation

* animated README landing page and docs/ guides ([#125](https://github.com/fizzi01/Perpetua/issues/125)) ([d631f2c](https://github.com/fizzi01/Perpetua/commit/d631f2cc54053f1e03918ffcd71812db8962cbd6))
* describe device identities, pairing and server choice in the README ([036841b](https://github.com/fizzi01/Perpetua/commit/036841b64ed2cd800b7e37dc0bc8a088e830d120))
* **input:** document macOS mouse emulation fallback ([21a06ff](https://github.com/fizzi01/Perpetua/commit/21a06ff4d7b9c96c6d8c5a3237ea6938b44f573d))

## [1.6.0](https://github.com/fizzi01/Perpetua/compare/v1.5.0...v1.6.0) (2026-07-23)


### Features

* cross-platform autostart functionality and build improvements ([#77](https://github.com/fizzi01/Perpetua/issues/77)) ([7c0c51b](https://github.com/fizzi01/Perpetua/commit/7c0c51b613cc95886d7a655fd569ac18501a8981))
* enhance connection handling with retries and server rediscovery ([7c0c51b](https://github.com/fizzi01/Perpetua/commit/7c0c51b613cc95886d7a655fd569ac18501a8981))
* Implement multi-monitor support and enhancements ([#75](https://github.com/fizzi01/Perpetua/issues/75)) ([6bfd772](https://github.com/fizzi01/Perpetua/commit/6bfd772d35688451c27b7cedb0cb349926e51d76))
* Implement per-client certificate issuance for mutual TLS ([#85](https://github.com/fizzi01/Perpetua/issues/85)) ([b355e51](https://github.com/fizzi01/Perpetua/commit/b355e515544428a744f1e43feb4af4d3a25b1178))
* Improve input handling ([#78](https://github.com/fizzi01/Perpetua/issues/78)) ([7ecdf9c](https://github.com/fizzi01/Perpetua/commit/7ecdf9c750f0f0d7acdb606a7a8fec60428e3978))
* refresh layout cache on monitor changes ([#80](https://github.com/fizzi01/Perpetua/issues/80)) ([5ade5ec](https://github.com/fizzi01/Perpetua/commit/5ade5ec15a5f6617748ee54f8b9ad84f337e12bf))
* **ui:** expose client and server certificate security details ([b355e51](https://github.com/fizzi01/Perpetua/commit/b355e515544428a744f1e43feb4af4d3a25b1178))


### Bug Fixes

* **certificates:** add clock skew tolerance for certificate validity and TLS handshakes ([b355e51](https://github.com/fizzi01/Perpetua/commit/b355e515544428a744f1e43feb4af4d3a25b1178))
* **certificates:** re-issue server leaf certificate when server IP changes ([b355e51](https://github.com/fizzi01/Perpetua/commit/b355e515544428a744f1e43feb4af4d3a25b1178))
* **connection:** derive client UID from certificate identity instead of persisted config ([b355e51](https://github.com/fizzi01/Perpetua/commit/b355e515544428a744f1e43feb4af4d3a25b1178))
* **connection:** prevent UID clobbering with UID-first client resolution ([b355e51](https://github.com/fizzi01/Perpetua/commit/b355e515544428a744f1e43feb4af4d3a25b1178))
* **connection:** reject duplicate or mismatched client identities during handshake ([b355e51](https://github.com/fizzi01/Perpetua/commit/b355e515544428a744f1e43feb4af4d3a25b1178))
* **gui:** fix splashscreen force close ([6bfd772](https://github.com/fizzi01/Perpetua/commit/6bfd772d35688451c27b7cedb0cb349926e51d76))
* **gui:** update host state when local IP changes ([6bfd772](https://github.com/fizzi01/Perpetua/commit/6bfd772d35688451c27b7cedb0cb349926e51d76))
* improve OS-level permissions handling and startup process ([#82](https://github.com/fizzi01/Perpetua/issues/82)) ([3fe0bd4](https://github.com/fizzi01/Perpetua/commit/3fe0bd487c2ea610169910234d9f319088a6c428))
* invisible cursor on critical layout change recovery ([#84](https://github.com/fizzi01/Perpetua/issues/84)) ([6c659de](https://github.com/fizzi01/Perpetua/commit/6c659de90bb3e99319a039cd79daa47be118dce2))
* **libei:** ensure atomic access to device and error states in _EiConnection ([6bfd772](https://github.com/fizzi01/Perpetua/commit/6bfd772d35688451c27b7cedb0cb349926e51d76))
* **mouse, Windows:** improve mouse capture and handling ([6bfd772](https://github.com/fizzi01/Perpetua/commit/6bfd772d35688451c27b7cedb0cb349926e51d76))


### Performance Improvements

* **mouse, Windows:** replace wx-based cursor handler with in-process management ([6bfd772](https://github.com/fizzi01/Perpetua/commit/6bfd772d35688451c27b7cedb0cb349926e51d76))

## [1.5.0](https://github.com/fizzi01/Perpetua/compare/v1.4.0...v1.5.0) (2026-05-16)


### Features

* add atomic file write utilities, add exception loggin in background tasks util ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* add support for stale certificate handling and notification ([#69](https://github.com/fizzi01/Perpetua/issues/69)) ([2e20f0d](https://github.com/fizzi01/Perpetua/commit/2e20f0d9147d2ae5b6572766af07435421a6b987))
* **config:** implement caching for config file loading to improve performance ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **daemon:** implement live accessibility permission checks on macOS ([#62](https://github.com/fizzi01/Perpetua/issues/62)) ([7d19528](https://github.com/fizzi01/Perpetua/commit/7d19528e053e294625c11ac69ced7cddd726450d))
* dynamic client approval and better OTP pairing process ([#66](https://github.com/fizzi01/Perpetua/issues/66)) ([0ed955a](https://github.com/fizzi01/Perpetua/commit/0ed955a219b8aa7cce9c07b0db56e26cd330a22b))
* implement pairing port configuration and runtime endpoint discovery ([#67](https://github.com/fizzi01/Perpetua/issues/67)) ([d0826d4](https://github.com/fizzi01/Perpetua/commit/d0826d4a4945ad3272a694ab8c89bb75cd9dfe4c))


### Bug Fixes

* **client:** enhance server discovery and background task management ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **clipboard:** update hash function to use blake2b ([86d8224](https://github.com/fizzi01/Perpetua/commit/86d82245d568dfc968deb5662c652549b6f8b66b))
* **config:** implement LRU caching for parsed config files and improve cache management ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **connection, exchange:** handle additional network-level disconnect  exceptions in stream and message processing ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **connection:** add EOF polling during handshake to handle TCP probes and improve connection reliability ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **crypto, runtime:** implement atomic file writes for certificate and endpoint data ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **crypto:** move PBKDF2 key derivation off the event loop  ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **cursor:** enhance mouse data handling with dedicated thread ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **daemon:** enhance delayed exit handling and logging for shutdown process ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **daemon:** force exit when process remain pending on stop ([7d19528](https://github.com/fizzi01/Perpetua/commit/7d19528e053e294625c11ac69ced7cddd726450d))
* **daemon:** improve signal handler registration and management for graceful shutdown ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **daemon:** limit concurrent command executions to prevent task accumulation ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **eventbus:** add warning for unknown event types in dispatch method ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **eventbus:** implement auto-disable for callbacks after consecutivefailures ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **event:** isolate event payloads from concurrent subscriber mutation ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **event:** track fire-and-forget tasks and surface dropped events ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **exchange:** implement message queue management with backpressure policy ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **exchange:** raise error if no send callbacks are configured to ensure transport layer is set ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **gui:** fix titlebar buttons not working on Wayland ([#60](https://github.com/fizzi01/Perpetua/issues/60)) ([7475b39](https://github.com/fizzi01/Perpetua/commit/7475b39eac65fd382e37a7be7ea59386ea5f29c4))
* improve the efficiency and reliability ([#64](https://github.com/fizzi01/Perpetua/issues/64)) ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **input:** always re-capture running loop on listener start ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* missing server UID without auto-discovery ([2e20f0d](https://github.com/fizzi01/Perpetua/commit/2e20f0d9147d2ae5b6572766af07435421a6b987))
* **mouse, keyboard:** improve thread handling and state management ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **mouse:** fix clicks being lost and improved double-click logic ([#68](https://github.com/fizzi01/Perpetua/issues/68)) ([5d38d54](https://github.com/fizzi01/Perpetua/commit/5d38d544c9a446aba5b8b0c809c5c3ae12fe0b18))
* **mouse:** fix cursor slowdown when dragging by avoiding same event spam ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **network:** drop stale chunk-reassembly buffers via TT ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **protocol:** optimize to_dict method using msgspec's asdict for improved performance ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **protocol:** replace base64 with msgpack for efficient binary payload handling ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **server:** ensure proper cleanup of pending approvals to avoid stale state ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **server:** set transport before signaling send readiness to prevent silent drops ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **service-discovery:** improve error handling and cleanup in mDNS service discovery ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **sharing:** handle OSError when retrieving resolved host from socket ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **sharing:** improve error handling for pairing request failures and update OTP logging ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **stream:** reset active state on stop to allow proper reconfiguration after reconnect, fixes clipboard stream drop ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))


### Performance Improvements

* **config:** write config in one call instead of char by char ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **event:** cache callback async flag and dedupe subscribers ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **event:** optimize event classes with slot-based instances to reduce memory allocation ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **exchange, message:** optimize message processing with zero-copy memoryview ([8ea1d8f](https://github.com/fizzi01/Perpetua/commit/8ea1d8fdfbcc68501dfa21420c858c3c4b897259))
* **metrics:** track running latency sum for O(1) average ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **model:** cache hostname-validation regex to module scope ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **model:** drop empty-write probe from StreamWriter.is_closed ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **net:** cache get_local_ip with a 30s TTL ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **network:** cache SSLContext per cert/key pair ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))
* **network:** set TCP_NODELAY on stream sockets ([cbf4462](https://github.com/fizzi01/Perpetua/commit/cbf4462aa0dc6f18e243a70bc33b2b6f40e66c99))


### Documentation

* add first-time setup, troubleshooting tips and improved structure ([d0826d4](https://github.com/fizzi01/Perpetua/commit/d0826d4a4945ad3272a694ab8c89bb75cd9dfe4c))

## [1.4.0](https://github.com/fizzi01/Perpetua/compare/v1.3.0...v1.4.0) (2026-03-10)


### Features

* append timestamp to temporary configuration file names for uniqueness ([9c30a1b](https://github.com/fizzi01/Perpetua/commit/9c30a1b79dcc00638e825252c14f7590c3c04997))
* complete Wayland support for GNOME and KDE ([#58](https://github.com/fizzi01/Perpetua/issues/58)) ([a24dced](https://github.com/fizzi01/Perpetua/commit/a24dced19373a649105ca38d9a0fcaea3c34b7c1))
* **daemon:** force shutdown on multiple signals ([640dc1e](https://github.com/fizzi01/Perpetua/commit/640dc1eb0fb62807f1d27ea38ea747dedef7c4e1))
* enhance client hostname validation during handshake ([422ce61](https://github.com/fizzi01/Perpetua/commit/422ce61bcd21d71ab24e05a3cc65eb5c8351421c))
* enhance clipboard functionalities with file list detection ([#53](https://github.com/fizzi01/Perpetua/issues/53)) ([255fb7a](https://github.com/fizzi01/Perpetua/commit/255fb7af70cf1d83ec36b39d6fd45ffa41e0d048))
* extend Wayland support client side ([#57](https://github.com/fizzi01/Perpetua/issues/57)) ([f4caa4d](https://github.com/fizzi01/Perpetua/commit/f4caa4dac4146ca87137a610f9e86a231dd8dd1c))
* **gui:** add local IP address retrieval and display in client and server tab ([5ae9744](https://github.com/fizzi01/Perpetua/commit/5ae9744dc18d80b335ae21ac648d21c3b55f82d5))
* **gui:** improve logging parsing and formatting ([5ae9744](https://github.com/fizzi01/Perpetua/commit/5ae9744dc18d80b335ae21ac648d21c3b55f82d5))
* implement hotkey functionality for screen switching and panic actions ([#56](https://github.com/fizzi01/Perpetua/issues/56)) ([5019296](https://github.com/fizzi01/Perpetua/commit/5019296413a85185d86b1fa8cc4abdf8aa598be7))
* **mouse:** enhance barrier activation handling and prevent spurious recaptures (Wayland) ([#59](https://github.com/fizzi01/Perpetua/issues/59)) ([640dc1e](https://github.com/fizzi01/Perpetua/commit/640dc1eb0fb62807f1d27ea38ea747dedef7c4e1))
* removed wx dependency on Linux, reducing build time and size ([a24dced](https://github.com/fizzi01/Perpetua/commit/a24dced19373a649105ca38d9a0fcaea3c34b7c1))
* support multiple IP addresses for clients and improve handshake ([#54](https://github.com/fizzi01/Perpetua/issues/54)) ([5ae9744](https://github.com/fizzi01/Perpetua/commit/5ae9744dc18d80b335ae21ac648d21c3b55f82d5))


### Bug Fixes

* adjust daemon shutdown handling ([8f8e6ab](https://github.com/fizzi01/Perpetua/commit/8f8e6ab81dcddc27b36dc2c64d6a5b673e3589d3))
* **daemon:** handle connection errors when sending rejection messages ([a24dced](https://github.com/fizzi01/Perpetua/commit/a24dced19373a649105ca38d9a0fcaea3c34b7c1))
* **gui:** fix logging auto scroll ([5ae9744](https://github.com/fizzi01/Perpetua/commit/5ae9744dc18d80b335ae21ac648d21c3b55f82d5))
* handle error during stream close ([5019296](https://github.com/fizzi01/Perpetua/commit/5019296413a85185d86b1fa8cc4abdf8aa598be7))
* **keyboard:** fix complex hotkeys not working in client uinput backend ([f4caa4d](https://github.com/fizzi01/Perpetua/commit/f4caa4dac4146ca87137a610f9e86a231dd8dd1c))
* **keyboard:** fix keyboard hotkeys parsing on Linux ([a24dced](https://github.com/fizzi01/Perpetua/commit/a24dced19373a649105ca38d9a0fcaea3c34b7c1))
* **keyboard:** force controller uinput backend for linux ([5019296](https://github.com/fizzi01/Perpetua/commit/5019296413a85185d86b1fa8cc4abdf8aa598be7))
* **keyboard:** update wrong caps lock state management in client controller ([f4caa4d](https://github.com/fizzi01/Perpetua/commit/f4caa4dac4146ca87137a610f9e86a231dd8dd1c))

## [1.3.0](https://github.com/fizzi01/Perpetua/compare/v1.2.4...v1.3.0) (2026-02-28)


### Features

* Add Linux support ([#52](https://github.com/fizzi01/Perpetua/issues/52)) ([d251016](https://github.com/fizzi01/Perpetua/commit/d25101647d55f11ac81352d045efaa834832ec82))


### Bug Fixes

* **client:** improve abort handling ([#48](https://github.com/fizzi01/Perpetua/issues/48)) ([9823faa](https://github.com/fizzi01/Perpetua/commit/9823faacab10a6fcb93d64709dd57058eaf84141))
* **config:** Fixed config save error on Windows and Linux ([d251016](https://github.com/fizzi01/Perpetua/commit/d25101647d55f11ac81352d045efaa834832ec82))
* **gui:** auto-discovery mode info popup not showing correctly ([#50](https://github.com/fizzi01/Perpetua/issues/50)) ([c3b6740](https://github.com/fizzi01/Perpetua/commit/c3b6740944e126e6cd9c3d678fe169ab2b0cf938))
* **gui:** avoid spamming force stop events with multiple presses ([9823faa](https://github.com/fizzi01/Perpetua/commit/9823faacab10a6fcb93d64709dd57058eaf84141))
* improve GUI performance on macos ([eafba5b](https://github.com/fizzi01/Perpetua/commit/eafba5bbe19021dc0f1a428d95924fdce1ff5a59))
* **mouse:** Improve double-click emulation ([d251016](https://github.com/fizzi01/Perpetua/commit/d25101647d55f11ac81352d045efaa834832ec82))

## [1.2.4](https://github.com/fizzi01/Perpetua/compare/v1.2.3...v1.2.4) (2026-02-18)


### Bug Fixes

* **daemon:** ensure graceful shutdown ([f1ff45f](https://github.com/fizzi01/Perpetua/commit/f1ff45f55df141589e861ffaf74171dd80486b43))
* **gui:** adjust splash-screen border-radius on Windows ([#45](https://github.com/fizzi01/Perpetua/issues/45)) ([9a1e8e1](https://github.com/fizzi01/Perpetua/commit/9a1e8e127ff8270a00c34f5e7d50b27777f26c6f))
* improve cpu usage and streams performance ([#43](https://github.com/fizzi01/Perpetua/issues/43)) ([f1ff45f](https://github.com/fizzi01/Perpetua/commit/f1ff45f55df141589e861ffaf74171dd80486b43))
* **launcher:** fix launcher behaviour ([f1ff45f](https://github.com/fizzi01/Perpetua/commit/f1ff45f55df141589e861ffaf74171dd80486b43))

## [1.2.3](https://github.com/fizzi01/Perpetua/compare/v1.2.2...v1.2.3) (2026-02-17)


### Bug Fixes

* **build:** update macOS app bundle configuration ([781d097](https://github.com/fizzi01/Perpetua/commit/781d097e81895d3688894d5fae283326fb3fa653))
* improve macOS dock icon suppression logic ([781d097](https://github.com/fizzi01/Perpetua/commit/781d097e81895d3688894d5fae283326fb3fa653))
* unhandle mdns service exception, general errors logging improvements ([#39](https://github.com/fizzi01/Perpetua/issues/39)) ([781d097](https://github.com/fizzi01/Perpetua/commit/781d097e81895d3688894d5fae283326fb3fa653))

## [1.2.2](https://github.com/fizzi01/Perpetua/compare/v1.2.1...v1.2.2) (2026-02-16)


### Bug Fixes

* extend mouse control to higher polling rates and improve double-click  ([#34](https://github.com/fizzi01/Perpetua/issues/34)) ([06029f3](https://github.com/fizzi01/Perpetua/commit/06029f35ea310b9947dab0cfcde0b9e8400ac7fb))
* **gui:** removed client hostname info when connected ([#38](https://github.com/fizzi01/Perpetua/issues/38)) ([517be4d](https://github.com/fizzi01/Perpetua/commit/517be4da2e685d2d36ce174b1571c5c777d063eb))
* **mouse:** fix sticky cursor when dragging ([3462bc9](https://github.com/fizzi01/Perpetua/commit/3462bc9c38cef6922fa4c98eb29dee733161c232))
* **network:** improve performance in receive and send data ([#37](https://github.com/fizzi01/Perpetua/issues/37)) ([3462bc9](https://github.com/fizzi01/Perpetua/commit/3462bc9c38cef6922fa4c98eb29dee733161c232))

## [1.2.1](https://github.com/fizzi01/Perpetua/compare/v1.2.0...v1.2.1) (2026-02-13)


### Bug Fixes

* **mouse:** optimize and fix edge crossing ([#31](https://github.com/fizzi01/Perpetua/issues/31)) ([c776755](https://github.com/fizzi01/Perpetua/commit/c7767550d5b584f1995e6a3c4277603109ce754d))
* overall mouse control performance boost and improvement ([#33](https://github.com/fizzi01/Perpetua/issues/33)) ([17e544c](https://github.com/fizzi01/Perpetua/commit/17e544cc460bd5d8ee0548b8513f4aaf3b7bbd32))


### Documentation

* update README for clarity and improved structure ([0f07e6c](https://github.com/fizzi01/Perpetua/commit/0f07e6c8faf74332aa49440d03991ac3163dd511))

## [1.2.0](https://github.com/fizzi01/Perpetua/compare/v1.1.0...v1.2.0) (2026-02-12)


### ⚠ BREAKING CHANGES

* **mouse:** clamp cursor position to screen bounds ([#25](https://github.com/fizzi01/Perpetua/issues/25))
* **keyboard:** keyboard events not being suppressed when caps lock is active on macOS

### Features

* **build:** avoid useless file copies ([0f3a417](https://github.com/fizzi01/Perpetua/commit/0f3a417db88c76f483b0ffce5faf1ec802bec6b8))
* **connection:** implement exponential backoff for client connection retry logic ([bd3665a](https://github.com/fizzi01/Perpetua/commit/bd3665aba60b2843aaa42d3198aea6ecdc286c1b))
* **cursor:** add previous app focus restore on Windows ([bd3665a](https://github.com/fizzi01/Perpetua/commit/bd3665aba60b2843aaa42d3198aea6ecdc286c1b))
* **gui:** enhance tray icon behaviour ([#28](https://github.com/fizzi01/Perpetua/issues/28)) ([73cd4ec](https://github.com/fizzi01/Perpetua/commit/73cd4ec00fc51458152790d651e20428ac40e153))
* **gui:** switch tray icon based on connection state on macOS ([30f5993](https://github.com/fizzi01/Perpetua/commit/30f599365cbacc315e8d9a8d93c54182eedd02bc))
* **keyboard:** enhance Caps Lock state management ([30f5993](https://github.com/fizzi01/Perpetua/commit/30f599365cbacc315e8d9a8d93c54182eedd02bc))
* **mouse:** improve screen crossing by preventing crossing while mouse main buttons are being pressed ([#23](https://github.com/fizzi01/Perpetua/issues/23)) ([7ef2cfa](https://github.com/fizzi01/Perpetua/commit/7ef2cfae9849223fb919fc1de60e2ef955bef2ce))
* optimize startup performance and behaviour ([#27](https://github.com/fizzi01/Perpetua/issues/27)) ([1d9b0c1](https://github.com/fizzi01/Perpetua/commit/1d9b0c1e8ba7ccc5f4446aafc3b263c23f3860c5))
* replace json with msgspec for improved performance in encoding/decoding ([1c6d249](https://github.com/fizzi01/Perpetua/commit/1c6d249e1e63b37ab3efc00292ed317e956c675f))


### Bug Fixes

* **connection:** cap error count to prevent overflow ([bd3665a](https://github.com/fizzi01/Perpetua/commit/bd3665aba60b2843aaa42d3198aea6ecdc286c1b))
* **cursor:** old focused app not getting focus again on macOS ([bd3665a](https://github.com/fizzi01/Perpetua/commit/bd3665aba60b2843aaa42d3198aea6ecdc286c1b))
* **gui:** update color variables for improved theming in log viewer ([13c28b8](https://github.com/fizzi01/Perpetua/commit/13c28b81adeb7bbf0ccd4d15945bcd019aa01050))
* inconsistent dock behaviour on macOS ([c8f2f02](https://github.com/fizzi01/Perpetua/commit/c8f2f02a9c7c080a6bcaddc136e0f856f77cbf5e))
* **keyboard:** keyboard events not being suppressed when caps lock is active on macOS ([30f5993](https://github.com/fizzi01/Perpetua/commit/30f599365cbacc315e8d9a8d93c54182eedd02bc))
* **mouse:** clamp cursor position to screen bounds ([#25](https://github.com/fizzi01/Perpetua/issues/25)) ([30f5993](https://github.com/fizzi01/Perpetua/commit/30f599365cbacc315e8d9a8d93c54182eedd02bc))
* **mouse:** hide dock icon on macOS when accessing controller position ([ad5b6e2](https://github.com/fizzi01/Perpetua/commit/ad5b6e2ca1d8d2135ec7427d393270c895b6bedc))
* **mouse:** reduce double-click detection time from 200 to 100ms ([7ef2cfa](https://github.com/fizzi01/Perpetua/commit/7ef2cfae9849223fb919fc1de60e2ef955bef2ce))
* **network:** missing target reassignment when sending messages in multicast ([1c6d249](https://github.com/fizzi01/Perpetua/commit/1c6d249e1e63b37ab3efc00292ed317e956c675f))
* some imports led to missing modules in nuitka build, wrong method signature ([49b5c4b](https://github.com/fizzi01/Perpetua/commit/49b5c4b71cd408224156e8b1f75733ca0128da88))
* suppress extra dock icon when client connects on macOS ([30f5993](https://github.com/fizzi01/Perpetua/commit/30f599365cbacc315e8d9a8d93c54182eedd02bc))
* unwanted previous app focus on start/stop server (macOS) ([9949ab1](https://github.com/fizzi01/Perpetua/commit/9949ab10b5cd8c040b11398543cb3246b68c189b))


### Documentation

* add tip in Usage section ([da90fb2](https://github.com/fizzi01/Perpetua/commit/da90fb2b84f875e26dfbc3ea0bbf79b58b33d013))


### Miscellaneous Chores

* release 1.2.0 ([b937304](https://github.com/fizzi01/Perpetua/commit/b937304297f5ae75ce8b3a70aca36aac4ecc85b8))

## [1.1.0](https://github.com/fizzi01/Perpetua/compare/v1.0.0...v1.1.0) (2026-02-05)


### Features

* **gui:** improve startup handling, implement splash screen, improve internal app state ([#16](https://github.com/fizzi01/Perpetua/issues/16)) ([ff2abfb](https://github.com/fizzi01/Perpetua/commit/ff2abfb7b0773c8db6a070e8de6e7bf463b89060))


### Bug Fixes

* **daemon:** unhandled exceptions when closing streams ([ff2abfb](https://github.com/fizzi01/Perpetua/commit/ff2abfb7b0773c8db6a070e8de6e7bf463b89060))
* **gui:** adjust window shadow and titlebar z-index on Windows, fixed splash-screen border radius ([#19](https://github.com/fizzi01/Perpetua/issues/19)) ([0791728](https://github.com/fizzi01/Perpetua/commit/0791728f4ae4abe15f2834cc6dd7f6f87effce75))
* **gui:** fix app unsync on startup ([ff2abfb](https://github.com/fizzi01/Perpetua/commit/ff2abfb7b0773c8db6a070e8de6e7bf463b89060))
* **gui:** fix critical error by ensuring shutdown command dispatch only if connected ([30f32b1](https://github.com/fizzi01/Perpetua/commit/30f32b17c74a40408b69785e7ca3f8abd6451361))
* **gui:** fixed wrong rendering on macos and missing rounded corners on splashscreen ([#18](https://github.com/fizzi01/Perpetua/issues/18)) ([30f32b1](https://github.com/fizzi01/Perpetua/commit/30f32b17c74a40408b69785e7ca3f8abd6451361))
* **protocol:** handle None case for single chunk in reconstruct_from_chunks ([#20](https://github.com/fizzi01/Perpetua/issues/20)) ([05f72b4](https://github.com/fizzi01/Perpetua/commit/05f72b40b480aa1d4e3e0ea9432e646173f8d3f8))


### Documentation

* add development setup instructions, minor changes ([868d38e](https://github.com/fizzi01/Perpetua/commit/868d38eaa81d517c9ceb488a5f671973a5527c9b))
* fix formatting of note in development instructions ([42801fd](https://github.com/fizzi01/Perpetua/commit/42801fd1f920bca0e9653d4d842f254909a8c607))
