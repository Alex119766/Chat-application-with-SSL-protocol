# Secure Chat Application

A group chat application developed for CPAN226 — Network Programming.
The application uses Python's ssl module to protect network
communication with TLS and stores conversations in a JSONL file.

## Team Responsibilities

- Jakob: TCP/TLS server and certificate configuration.
- Sofía: Tkinter client and user interface.
- Andrés: JSONL storage and shared communication protocol.

## Current Status

The storage and communication protocol modules are implemented.
The complete application requires integration with the server
and client modules.

## Message Storage

The server stores chat messages in `data/chat_history.jsonl`.
Each line contains one JSON record with exactly four string fields:

```json
{"id":"example-id","username":"Alex","text":"Hello!","timestamp":"2026-12-02T15:00:00+00:00"}
```

Import the storage functions:

```python
from storage import init_storage, save_message, get_recent_messages
```

- `init_storage()`: creates the directory and history file if needed.
  Call it once when the server starts.
- `save_message(message)`: validates and appends a record.
- `get_recent_messages(limit=50)`: returns the latest valid records,
  ordered from oldest to newest.

A shared lock coordinates file access between threads in one server
process. Invalid history records are skipped with a warning.

The history file is excluded from Git. TLS protects messages during
transmission; the history file stores them as readable text.

## Communication Protocol

Import the shared functions and exception:

```python
from protocol import send_packet, receive_packets, ProtocolError
```

Messages are JSON objects encoded as UTF-8 and terminated by a
newline (`\n`). The maximum packet size is 65,536 bytes, including
the newline.

Send a packet through a connected socket:

```python
send_packet(sock, {"type": "message", "text": "Hello!"})
```

Receive packets:

```python
for packet in receive_packets(sock):
    print(packet)
```

`receive_packets()` supports messages split across multiple receptions
and multiple messages arriving in one reception.

Invalid packets raise `ProtocolError`. Normal connection closure ends
iteration; closure with an incomplete packet raises `ProtocolError`.
Network errors propagate to the caller.

Use only one receiver per socket. If multiple threads send through
the same socket, protect all sends with a shared lock for that connection.

These helpers handle message formatting. The server and client must
configure TLS and validate application fields such as usernames
and message text.