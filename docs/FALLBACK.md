# When Winston has no tool for it

Craige will ask for things nobody planned. Winston tries them anyway, in this order, one move at a time. Claude picks the move; the code decides what it may do.

1. **A small tool** he writes himself and runs in the sandbox on the Pi: sums, conversions, public web services and MCP servers (`winston_workshop.py`).
2. **A website or portal**, in Winston's own window on the PC. Craige signs in there himself. Paying, approving, sending and deleting stay his to press.
3. **A look at the screen**, when something there is stuck.
4. **Walking him through it**, one step at a time, until it works (`winston_fallback.py`).

It starts when no tool fits, and by itself when a search, a print or a PC check fails. At most 12 moves for a request and 60 a day.

## What keeps it safe

| Rule | Where |
|---|---|
| Looking and trying things in the sandbox is free. What goes out, changes, shows something private or stays needs his fingerprint. Secrets, money, deleting and Winston's rules: never. | `permissions.py` |
| No walk-through starts without his fingerprint. After text from a website, a tool or the screen has come in, it needs a new one. | `winston_fallback.py` |
| How to sign in is never explained in WhatsApp or on the phone, only at his desk. | `SIGNS_IN` |
| Remote-control apps, switching off protection, commands, new users, and passing on passwords or codes are never explained, whoever asks. Nathan is told. | `UNSAFE` |
| A website that isn't set up wants the finger each time, may only be that website, and ends when a sign-in page elsewhere appears. | `browser.new_site` |
| A yes from the phone page needs a fingerprint less than two minutes old. | `winston_phone.py` |
| The sandbox has no network and can't see Winston's files. It is installed only if nothing gets out of it. | `install_workshop.py` |

A planted instruction can't always be recognised, so none of this depends on recognising one.
A word list can miss something. The fingerprint and the sign-in window are the real limits; the list is a second net.

## Not covered

What each device in the house uses on the router. The PC check sees this PC's own link, signal and internet speed.
