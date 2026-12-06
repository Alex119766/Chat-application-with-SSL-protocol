import json
import logging
import queue
import socket
import ssl
import threading
import uuid
from datetime import datetime, timezone

from protocol import send_packet, receive_packets
from storage import init_storage, save_message, get_recent_messages

HOST = "0.0.0.0"
PORT = 5000
CERT_FILE = "certs/server.crt"
KEY_FILE = "certs/server.key"

HANDSHAKE_TIMEOUT = 10      # seconds allowed for the TLS handshake
JOIN_TIMEOUT = 30           # seconds allowed to send the join packet afterwards
OUTBOX_LIMIT = 200          # queued packets before a slow client is dropped
HISTORY_LIMIT = 50
MAX_PACKET_BYTES = 64 * 1024
MAX_USERNAME = 20
MAX_TEXT = 2000
LINE_BREAKS = "\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029"

log = logging.getLogger("server")

clients = {}                    # username.casefold() -> Client
state_lock = threading.Lock()   # guards `clients` AND keeps join/save/broadcast in order


class Client:
    """One connected client: socket, write lock and an outgoing queue."""

    def __init__(self, sock, addr):
        self.sock = sock
        self.addr = addr
        self.username = None
        self.dead = False
        self.write_lock = threading.Lock()      # one lock per connection
        self.outbox = queue.Queue(maxsize=OUTBOX_LIMIT)

    @property
    def label(self):
        return f"{self.username or 'unknown'}@{self.addr[0]}:{self.addr[1]}"

    def send_now(self, packet):
        """Write one packet immediately. Every write goes through the write lock."""
        with self.write_lock:
            send_packet(self.sock, packet)

    def enqueue(self, packet):
        """Queue a packet without ever blocking. A client whose queue is full gets dropped."""
        try:
            self.outbox.put_nowait(packet)
            return True
        except queue.Full:
            log.warning("%s is too slow, dropping it", self.label)
            self.kill()
            return False

    def start_writer(self):
        threading.Thread(target=self._writer, daemon=True).start()

    def _writer(self):
        while True:
            packet = self.outbox.get()
            if packet is None:
                return
            try:
                self.send_now(packet)
            except Exception as exc:
                log.info("write to %s failed: %s", self.label, exc)
                self.kill()
                return

    def kill(self):
        """Shut the socket so the reader thread wakes up and cleans up."""
        self.dead = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except (OSError, ValueError):
            pass

    def close(self):
        try:
            self.outbox.put_nowait(None)    # stop the writer thread
        except queue.Full:
            pass
        self.kill()
        try:
            self.sock.close()
        except OSError:
            pass

def broadcast_locked(packet, skip=None):
    """Queue a packet for every client. Caller must hold state_lock."""
    for c in list(clients.values()):
        if c is not skip:
            c.enqueue(packet)

def check_username(value):
    """Return (clean_name, None) or (None, error_text)."""
    if not isinstance(value, str):
        return None, "Invalid username"
    if any(ch in value for ch in LINE_BREAKS):
        return None, "Invalid username: line breaks are not allowed"
    name = value.strip()
    if not 1 <= len(name) <= MAX_USERNAME:
        return None, f"Invalid username: must be 1-{MAX_USERNAME} characters"
    return name, None


def history_packets(records):
    """Split records into history packets that each stay under 64 KiB.

    Sizes are measured with json.dumps defaults (spaces, ASCII escapes), which is
    never smaller than a compact encoding, so the real packet always fits.
    Always returns at least one packet, even when the history is empty.
    """
    base = len(json.dumps({"type": "history", "messages": []}).encode("utf-8")) + 1
    packets, batch, size = [], [], base
    for rec in records:
        rec_size = len(json.dumps(rec).encode("utf-8")) + 2     # +2 for ", "
        if base + rec_size > MAX_PACKET_BYTES:
            log.error("history record %s is too large, skipping it", rec.get("id"))
            continue
        if size + rec_size > MAX_PACKET_BYTES:
            packets.append({"type": "history", "messages": batch})
            batch, size = [], base
        batch.append(rec)
        size += rec_size
    packets.append({"type": "history", "messages": batch})
    return packets


def register(client, username):
    """Add the client and queue welcome + history. Returns an error text or None.

    Reading history and registering happen under the same lock that save+broadcast
    uses, so a message is either in the history or broadcast live, never both
    and never neither.
    """
    key = username.casefold()
    with state_lock:
        if key in clients:
            return "Username already in use"
        try:
            history = get_recent_messages(HISTORY_LIMIT)
        except Exception:
            log.exception("could not load history for %s", username)
            return "Could not load chat history"
        client.username = username
        client.enqueue({"type": "welcome", "username": username})
        for packet in history_packets(history):
            client.enqueue(packet)
        clients[key] = client
        broadcast_locked({"type": "system", "text": f"{username} joined"}, skip=client)
    client.start_writer()
    return None


def unregister(client):
    if client.username is None:
        return
    with state_lock:
        if clients.get(client.username.casefold()) is not client:
            return
        del clients[client.username.casefold()]
        broadcast_locked({"type": "system", "text": f"{client.username} disconnected"})
    log.info("%s disconnected (%d connected)", client.label, len(clients))


def handle_message(client, packet):
    text = packet.get("text")
    if not isinstance(text, str) or not 1 <= len(text) <= MAX_TEXT or not text.strip():
        client.enqueue({"type": "error", "text": f"Invalid message: 1-{MAX_TEXT} characters, not blank"})
        return
    record = {
        "id": str(uuid.uuid4()),
        "username": client.username,
        "text": text,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    with state_lock:
        try:
            save_message(dict(record))      # save first, broadcast only if it worked
        except Exception:
            log.exception("could not save message from %s", client.label)
            client.enqueue({"type": "error", "text": "Message could not be saved"})
            return
        broadcast_locked({"type": "message", **record})


def serve(client):
    """Join handshake, then the message loop. Returns when the client is done."""
    client.sock.settimeout(JOIN_TIMEOUT)
    packets = receive_packets(client.sock)

    join = next(packets, None)
    if join is None:
        return
    if not isinstance(join, dict) or join.get("type") != "join":
        client.send_now({"type": "error", "text": "First packet must be a join"})
        return
    username, problem = check_username(join.get("username"))
    problem = problem or register(client, username)
    if problem:
        client.send_now({"type": "error", "text": problem})
        return
    log.info("%s joined (%d connected)", client.label, len(clients))
    client.sock.settimeout(None)    # idle clients are fine after joining

    for packet in packets:
        kind = packet.get("type") if isinstance(packet, dict) else None
        if kind == "message":
            handle_message(client, packet)
        elif kind == "leave":
            return
        else:
            client.enqueue({"type": "error", "text": "Unknown packet type"})


def handle_connection(ctx, raw, addr):
    """Runs in its own thread, so a slow handshake never blocks accept()."""
    log.info("connection from %s:%s", addr[0], addr[1])
    raw.settimeout(HANDSHAKE_TIMEOUT)
    try:
        sock = ctx.wrap_socket(raw, server_side=True)
    except (ssl.SSLError, OSError) as exc:
        log.warning("TLS handshake with %s:%s failed: %s", addr[0], addr[1], exc)
        raw.close()
        return
    log.info("TLS established with %s:%s: %s, %s", addr[0], addr[1], sock.version(), sock.cipher()[0])

    client = Client(sock, addr)
    try:
        serve(client)
    except TimeoutError:
        log.warning("%s did not send a join packet in time", client.label)
    except ValueError as exc:       # bad JSON, bad UTF-8 or oversized packet
        if not client.dead:
            log.warning("malformed packet from %s: %s", client.label, exc)
            try:
                client.send_now({"type": "error", "text": "Malformed packet"})
            except Exception:
                pass
    except OSError as exc:
        log.info("connection with %s ended: %s", client.label, exc)
    except Exception:
        log.exception("unexpected error with %s", client.label)
    finally:
        unregister(client)
        client.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_storage()

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(CERT_FILE, KEY_FILE)

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(10)
    server.settimeout(1.0)          # lets Ctrl+C work on Windows
    log.info("listening on %s:%d (TLS 1.2 minimum)", HOST, PORT)

    try:
        while True:
            try:
                raw, addr = server.accept()
            except TimeoutError:
                continue
            except OSError as exc:
                log.error("accept failed: %s", exc)
                continue
            threading.Thread(target=handle_connection, args=(ctx, raw, addr), daemon=True).start()
    except KeyboardInterrupt:
        log.info("shutting down")
    finally:
        server.close()


if __name__ == "__main__":
    main()