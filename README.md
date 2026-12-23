# LightDock Pro (Docklight Scripting V2.4 — Unlimited Edition)

A full-featured, 100% unlocked, restriction-free serial, network, named pipe, and USB HID protocol testing, simulation, monitoring, and scripting suite inspired by Docklight Scripting V2.4.

## Key Features (100% Unlocked & Unlimited)
- **Project & Sequence Management**: Unlimited Send/Receive sequences, unlimited sequence length, `.ptp` save/load, `_auto.pts` pairing, sequence import, and per-sequence documentation.
- **Communication Channels**:
  - **Serial COM** (`RS232`, `RS422`, `RS485`, custom baud rates, manual `RTS`/`DTR`, `CTS`/`DSR`/`DCD`/`RI` live LEDs, `RTS/CTS`, `XON/XOFF`, `RS485` transceiver toggle, `Break`, 9-bit parity switching).
  - **TCP / UDP** (TCP Client, unlimited multi-client TCP Server, `PROXY`, UDP Peer & UDP Server).
  - **Windows Named Pipes** (`PIPE:`, `PIPEREAD:`, `PIPEWRITE:`) & **USB/Bluetooth HID** (`USBHID:VID:PID`, `:P`, `:I`).
  - **Monitoring Mode**: Dual-channel monitoring with optional Data Forwarding.
- **Checksums & Pattern Matching**:
  - `MOD256`, `XOR`, `-MOD256`/`LRC`, `LRC-ASCII`, `MOD65536`, `CRC-7`, `CRC-8`, `CRC-DOW`, `CRC-CCITT`, `CRC-XMODEM`, `CRC-16`, `CRC-MODBUS`, `CRC-32`, and generic `CRC:width,poly,init,finalXor,refIn,refOut`.
  - Wildcards (`?`, `#`), Function characters (`&`, `%`, `!`, `^`), and Comment Macros (`%_S`, `%_L`, `%_T`, `%_C`, `%_X`, `%_I`, `%_N`, `%_A`, `%_H`, `%_D`, `%_B`).
- **Unlimited Logging**: Simultaneous `.txt`, `.htm` (customizable templates), and `.rtf` across ASCII, HEX, Decimal, and Binary, plus High-Speed logging and `PlaybackLogFile`.
- **Scripting Engine**: Full VBScript (`DL.*`, `Debug.*`, `FileInput`/`FileOutput`, `DL_OnSend()`, `DL_OnReceive()`, `#include`, unlimited side channels) + native Python (`#python`).

## Quick Start
```bash
pip install -r requirements.txt
python main.py
```

## Run Tests
```bash
python -m unittest discover -s tests -v
```
