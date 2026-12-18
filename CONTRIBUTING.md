# Contributing

This guide is for contributors and people building from source. End users can grab the prebuilt binaries from [Releases](https://github.com/fizzi01/Perpetua/releases/latest).

- [Prerequisites](#prerequisites)
- [Development setup](#development-setup)
- [Building](#building)

## Prerequisites

- Python Environment:
    - Python 3.11 or 3.12
    - Poetry
- GUI Framework:
    - Node.js (CI builds with Node 24)
    - Rust (stable toolchain)

### Platform-specific requirements

- *macOS:*
    - Xcode Command Line Tools
        ```bash
        xcode-select --install
        ```
    - Dependencies needed to build `uvloop`
        ```bash
        brew install automake autoconf libtool ccache
        ```

- *Windows:*
    - Microsoft C++ Build Tools: Install the "Desktop development with C++" workload from [Visual Studio Build Tools](https://visualstudio.microsoft.com/downloads/#build-tools-for-visual-studio-2022)

- *Linux:*
    ```bash
        sudo apt-get update
        sudo apt-get install -y \
            libgtk-3-dev \
            automake \
            libtool \
            libwebkit2gtk-4.1-dev \
            build-essential \
            pkg-config \
            curl \
            wget \
            file \
            libxdo-dev \
            libssl-dev \
            libtiff-dev \
            libayatana-appindicator3-dev \
            librsvg2-dev \
            patchelf \
            fakeroot
    ```

> [!NOTE]
> **Windows versions prior to Windows 10 (1803)** require [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/) to be installed manually.

## Development setup

In development mode the two components run independently - the Rust GUI
launches via `npm run tauri dev` and the Python daemon is started manually
in a separate terminal.

1. **Install Python dependencies:**
   ```bash
   poetry install
   ```

2. **Start the daemon**:
   ```bash
   python src/launcher.py
   # or, after `poetry install`:
   poetry run launcher
   ```

3. **Install GUI dependencies (optional, if you need to modify the GUI):**
   ```bash
   cd src-gui
   npm install   # first time only
   npm run tauri dev
   ```

   The Tauri dev server supports hot-reload for the frontend. In debug
   builds the Rust binary does **not** spawn the daemon automatically.

## Building

The project includes both a build script and Makefile for convenient building.

### Quick start

1. Clone the repository:
   ```bash
   git clone https://github.com/fizzi01/Perpetua.git
   cd Perpetua
   ```

2. Install Python dependencies:
   ```bash
   poetry install
   # or
   pip install .
   # or
   make install-build
   ```

3. Run the build:
   ```bash
   poetry run python build.py
   # or
   make build
   ```

### Advanced build options

Using Poetry:

```bash
# Debug build
poetry run python build.py --debug

# Skip GUI build (build daemon only)
poetry run python build.py --skip-gui

# Skip daemon build (build GUI only)
poetry run python build.py --skip-daemon

# Clean build artifacts before building
poetry run python build.py --clean
```

Using Make:

```bash
# Debug build
make build-debug

# Build daemon only
make build-daemon

# Build GUI only
make build-gui

# Release build with clean
make build-release

# Clean build artifacts
make clean
```

### Manual build steps

For manual builds or troubleshooting, follow these steps:

Build GUI:
```bash
cd src-gui
npm install
npm run tauri build
```

Build Daemon:
```bash
# From project root
poetry run python build.py --skip-gui
```
