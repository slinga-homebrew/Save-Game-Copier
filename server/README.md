# SGC PC server

`sgc_server.py`: Python program that runs on the PC and talks to Save Game Copier on the Saturn, over the serial link or
over the NetLink modem (which reaches the PC as TCP/IP). It serves a folder of `.BUP` saves and implements the SGC
Server Protocol, draft 0.1 (`sgc4-protocol.md`).

Usage:

- Modem: `python3 sgc_server.py --tcp <host>:<port>` (SGC's NetLink port is 21319; dial code 199412). For Yabause:
  `--tcp 127.0.0.1:21319`
- Serial: `python3 sgc_server.py --serial <device> --baud <rate>` (needs `pip install pyserial`; `--baud` is required
  until the Saturn's serial rate is confirmed)
- `--dir <folder>`: folder to serve saves from; defaults to the current directory

Behavior:

- Saves are `<fileName>.BUP` files (64-byte BUP header + data); any `.BUP` file copied into the folder by hand shows up.
  Files without a `Vmem` header are skipped with a warning.
- Writes go to a temporary `.sgc_server-*.tmp` file in the folder and are renamed into place only after `WRITE_END`'s
  size and CRC-32 check out. An existing save is replaced only when the Saturn sets the overwrite flag.
- TCP: one Saturn at a time; after BYE, a hang-up or 10 silent minutes, it goes back to listening. Serial: the port
  stays open, and the server waits for the next HELLO after BYE.
- Serial: the pause between sent bytes is the fixed constant `SERIAL_GAP_US` in `sgc_server.py` (not an option); 0 for
  now, to tune on hardware.
- Logs connections, commands, write progress, retries and dropped frames.

Status (2026-12-28): TCP tested against a throwaway Python client on Linux, not yet against SGC or Yabause. Serial only
tested with a fake port object, not on a real serial port.

Differences from the spec:

- Save names of up to 12 bytes are accepted and listed (the BUP header field is 12 bytes and libslinga's CD device keeps
  all 12); the spec says 11.
