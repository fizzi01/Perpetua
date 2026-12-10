# Pairing & networking

How servers and clients find each other, pair, and stay connected.

- [First connection and OTP pairing](#first-connection-and-otp-pairing)
- [Server: managing clients](#server-managing-clients)
- [Client: choosing a server](#client-choosing-a-server)
- [Listening address](#listening-address)
- [Firewall ports](#firewall-ports)

## First connection and OTP pairing

1. The `Client` starts and asks the `Server` to pair (*Secure connection* must be on, as by default).
2. The `Server` shows an OTP under the power button (or generate one in `Server > Security`).
3. Enter the OTP on the `Client`.
4. The `Server` shows an Allow/Deny card. **Allow** adds the client and opens the [Layout Editor](multi-monitor.md#the-layout-editor).

How it is secured:

- **Device ID:** each installation creates its own key pair; the Device ID is the SHA-256 of its certificate. It is unique to that key, and nobody can present that certificate without the private key, which never leaves the machine. Names and addresses identify nothing.
- **OTP:** it never travels over the network. Both sides prove they know it with **CPace** (a password-authenticated key exchange): an eavesdropper learns nothing, a guesser gets one try per exchange. It lasts 30 s by default (`OTP Timeout` in `Server > Options`), works once and is burned after 5 wrong attempts.
- **Connections:** mutual TLS, only between paired devices.
- **One port:** pairing and data share the server port; each connection starts with a 4-byte preamble saying which.
- **Per user:** two accounts on the same machine are two devices.

> **Secure connection off** (`Server > Options`): no encryption and no verification; anyone on the LAN can pass as a client.

> **Upgrading from a version with a CA:** old certificates move to `legacy/`, every device pairs once more, and old clients stay in `Server > Clients` as offline entries to remove by hand.

## Server: managing clients

- **Setup** (device identity, network binding) is automatic. To listen on one network only, see [Listening address](#listening-address).
- **Adding a client:** it pairs with the OTP shown on the server, then you **Allow** it; the Layout Editor opens. See [First connection and OTP pairing](#first-connection-and-otp-pairing).
- **Removing a client** (`Server > Clients`) also forgets its pairing: it has to pair and be allowed again.
- **Clipboard-only clients:** a connected client with no `placements` (and no meaningful `screen_position`) is outside the mouse/keyboard layout but still receives the clipboard, within `streams_enabled`.

## Client: choosing a server

- **Server field empty (default):** the client connects to any server it is paired with, the most recently used first. It finds them over mDNS and also remembers their last address, so it reconnects where discovery does not reach. With no paired server around, a single new server is offered for pairing; with several, you pick one.
- **Server field set** (hostname or IP, `Client > Options`): the client connects only there. Perpetua never changes this field.
- **`Client > Servers`** lists the paired servers; **Unpair** forgets one (a new OTP is needed to connect again).

The **Network addresses** button next to the client's hostname lists the machine's own addresses, useful to match the one shown in the server's Allow/Deny card.

## Listening address

For machines with several networks.

By default (`Auto (all interfaces)`) the server listens on every interface and advertises every usable address, one mDNS responder per interface, and the client keeps the first that answers. Two machines joined by a direct ethernet cable work without configuration.

To restrict it to one network, open `Server > Options`:

- **Listen on** picks the address. Entries are labelled `Name - IP/prefix`, and `(default route)` marks the one that reaches the internet. Loopback and link-local (`169.254.x.x`) addresses can be selected here, but are never chosen automatically.
- The button next to it lists the addresses clients are given, with a copy button for each `ip:port`.

What the server advertises follows what it listens on: with a single address selected, that is the only one published and the only one that accepts connections. `Auto` publishes them all.

The address is applied at startup, like `port`, so it can only be changed while the server is stopped. On `Auto`, an interface that shows up later, e.g. a cable plugged in after startup, is picked up within 30 seconds.

If the selected address is no longer on the machine, the server does not start and says so. Pick another one, or go back to `Auto`.

Devices are recognized by their identity, not by their addresses: changing the address, the network or the interface never requires pairing again.

## Firewall ports

For a LAN-only setup only the `Server` needs inbound rules:

- TCP `55655` (`port`): data and pairing.
- UDP `5353`: mDNS auto-discovery.

The `Client` only makes outbound connections.
