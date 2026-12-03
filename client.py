import tkinter as tk
from tkinter import ttk, messagebox
import ssl
import socket
import threading
import queue
import os

from protocol import send_packet, receive_packets, ProtocolError

# Configuration
DEFAULT_HOST = "localhost"
DEFAULT_PORT = 5000

MAX_USERNAME_LENGTH = 20
MAX_MESSAGE_LENGTH = 2000

CERTIFICATE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "certs",
    "server.crt"
)

event_queue = queue.Queue()

# Connection state
client_socket = None
connection_state = "disconnected"
current_username = None
current_session = 0
send_lock = None
chat_ready = False
app_closing = False

# Main window
root = tk.Tk()
root.title("Secure Chat Application")
root.geometry("900x650")
root.minsize(700, 500)
root.configure(bg="#F4F7FC")

# Colors
BG_COLOR = "#F4F7FC"
CARD_COLOR = "#FFFFFF"
PRIMARY_COLOR = "#5479B8"
TEXT_COLOR = "#263B5A"
SECONDARY_COLOR = "#718096"

# Styles
style = ttk.Style()
style.theme_use("clam")

style.configure(
    "TEntry",
    padding=8,
    fieldbackground=CARD_COLOR
)

style.configure(
    "Primary.TButton",
    font=("Helvetica", 10, "bold"),
    padding=8,
    background=PRIMARY_COLOR,
    foreground="white"
)

style.configure(
    "Secondary.TButton",
    font=("Helvetica", 10),
    padding=8
)

# Chat display functions
def display_message(text):
    """Display text in the conversation area."""

    chat_display.configure(state="normal")
    chat_display.insert("end", text + "\n")
    chat_display.see("end")
    chat_display.configure(state="disabled")


def set_connection_controls(enabled):
    """Enable or disable connection input fields."""

    state = "normal" if enabled else "disabled"

    host_entry.configure(state=state)
    port_entry.configure(state=state)
    username_entry.configure(state=state)


# Connection functions
def connect_to_server():
    """Validate input and start a background connection."""

    global connection_state, current_session, chat_ready

    if connection_state != "disconnected":
        return

    host = host_entry.get().strip()
    port_text = port_entry.get().strip()
    raw_username = username_entry.get()

    # Validate host
    if not host:
        messagebox.showerror(
            "Connection Error",
            "Please enter a host."
        )
        return

    # Validate port
    if not port_text.isdigit() or not (
        1 <= int(port_text) <= 65535
    ):
        messagebox.showerror(
            "Connection Error",
            "Please enter a valid port."
        )
        return

    # Validate username
    if "\n" in raw_username or "\r" in raw_username:
        messagebox.showerror(
            "Connection Error",
            "Username cannot contain line breaks."
        )
        return

    username = raw_username.strip()

    if not username or len(username) > MAX_USERNAME_LENGTH:
        messagebox.showerror(
            "Connection Error",
            f"Username must contain 1 to {MAX_USERNAME_LENGTH} characters."
        )
        return

    port = int(port_text)

    # Start a new session
    current_session += 1
    session = current_session

    connection_state = "connecting"
    chat_ready = False

    connect_button.configure(state="disabled")
    disconnect_button.configure(state="disabled")
    set_connection_controls(False)

    display_message("Connecting to the secure server...")

    # Establish connection outside the Tkinter main thread
    threading.Thread(
        target=connection_worker,
        args=(host, port, username, session),
        daemon=True
    ).start()

def connection_worker(host, port, username, session):
    """Establish TCP and TLS connection in a background thread."""

    tcp_socket = None
    secure_socket = None

    try:
        # Create TCP connection
        tcp_socket = socket.create_connection(
            (host, port),
            timeout=5
        )

        # Configure TLS with certificate verification enabled
        context = ssl.create_default_context(
            cafile=CERTIFICATE_PATH
        )

        # Establish TLS connection and verify server hostname
        secure_socket = context.wrap_socket(
            tcp_socket,
            server_hostname=host
        )

        # Ignore results from an old or closed session
        if app_closing or session != current_session:
            secure_socket.close()
            return

        # Remove connection timeout for normal communication
        secure_socket.settimeout(None)

        # Send join request
        send_packet(
            secure_socket,
            {
                "type": "join",
                "username": username
            }
        )

        # Notify the main thread that connection succeeded
        event_queue.put(
            ("connected", session, (secure_socket, username))
        )

        # Start receiving packets
        receiver_thread = threading.Thread(
            target=receive_messages,
            args=(secure_socket, session),
            daemon=True
        )
        receiver_thread.start()

    except (OSError, ssl.SSLError, ProtocolError) as error:

        if secure_socket is not None:
            secure_socket.close()
        elif tcp_socket is not None:
            tcp_socket.close()

        event_queue.put(
            ("connect_error", session, str(error))
        )


def receive_messages(secure_socket, session):
    """Receive server packets outside the Tkinter main thread."""

    try:
        for packet in receive_packets(secure_socket):

            event_queue.put(
                ("packet", session, packet)
            )

    except (OSError, ssl.SSLError, ProtocolError) as error:

        event_queue.put(
            ("network_error", session, str(error))
        )

    finally:
        event_queue.put(
            ("disconnected", session, None)
        )

# Message processing
def process_server_packet(packet):
    """Process packets received from the server."""

    global chat_ready

    packet_type = packet.get("type")

    if packet_type == "welcome":

        username = packet.get(
            "username",
            current_username
        )

        display_message(
            f"Connected successfully as {username}."
        )

        chat_ready = True

        message_entry.configure(state="normal")
        send_button.configure(state="normal")
        message_entry.focus_set()

    elif packet_type == "history":

        messages = packet.get("messages", [])

        for message in messages:

            timestamp = message.get("timestamp", "")
            username = message.get("username", "Unknown")
            text = message.get("text", "")

            display_message(
                f"[{timestamp}] {username}: {text}"
            )

    elif packet_type == "message":

        timestamp = packet.get("timestamp", "")
        username = packet.get("username", "Unknown")
        text = packet.get("text", "")

        display_message(
            f"[{timestamp}] {username}: {text}"
        )

    elif packet_type == "system":

        display_message(
            f"* {packet.get('text', '')}"
        )

    elif packet_type == "error":

        error_text = packet.get(
            "text",
            "Unknown server error."
        )

        chat_ready = False

        message_entry.configure(state="disabled")
        send_button.configure(state="disabled")

        display_message(
            f"Server error: {error_text}"
        )

        messagebox.showerror(
            "Server Error",
            error_text
        )

def process_event_queue():
    """Process network events on the Tkinter main thread."""

    global client_socket
    global connection_state
    global current_username
    global send_lock
    global chat_ready

    while not event_queue.empty():

        event_type, session, data = event_queue.get()

        # Ignore events from previous sessions
        if session != current_session:
            continue

        if event_type == "connected":

            secure_socket, username = data

            client_socket = secure_socket
            current_username = username
            send_lock = threading.Lock()

            connection_state = "connected"

            disconnect_button.configure(
                state="normal"
            )

            display_message(
                "Secure TLS connection established. Waiting for server welcome..."
            )

        elif event_type == "connect_error":

            connection_state = "disconnected"
            client_socket = None
            current_username = None
            send_lock = None
            chat_ready = False

            connect_button.configure(state="normal")
            disconnect_button.configure(state="disabled")

            set_connection_controls(True)

            message_entry.configure(state="disabled")
            send_button.configure(state="disabled")

            display_message(
                f"Connection failed: {data}"
            )

            messagebox.showerror(
                "Connection Error",
                f"Could not establish a secure connection:\n{data}"
            )

        elif event_type == "packet":

            if connection_state == "connected":
                process_server_packet(data)

        elif event_type == "network_error":

            if connection_state != "closing":
                display_message(
                    f"Network error: {data}"
                )

        elif event_type == "disconnected":

            if connection_state == "closing":
                display_message(
                    "Disconnected from the server."
                )

            elif connection_state == "connected":
                display_message(
                    "Connection to the server was lost."
                )

                messagebox.showwarning(
                    "Disconnected",
                    "The connection to the server was unexpectedly closed."
                )

            connection_state = "disconnected"

            if client_socket is not None:
                try:
                    client_socket.close()
                except OSError:
                    pass

            client_socket = None
            current_username = None
            send_lock = None
            chat_ready = False

            connect_button.configure(state="normal")
            disconnect_button.configure(state="disabled")

            set_connection_controls(True)

            message_entry.configure(state="disabled")
            send_button.configure(state="disabled")

    if not app_closing:
        root.after(100, process_event_queue)

# Send message
def send_message():
    """Validate and send a chat message in the background."""

    if not chat_ready or client_socket is None:
        return

    message = message_entry.get()

    # Reject empty or whitespace-only messages
    if not message.strip():
        messagebox.showwarning(
            "Message Error",
            "Please enter a message before sending."
        )
        return

    # Reject messages that exceed the maximum length
    if len(message) > MAX_MESSAGE_LENGTH:
        messagebox.showerror(
            "Message Error",
            f"Messages cannot exceed {MAX_MESSAGE_LENGTH} characters."
        )
        return

    secure_socket = client_socket
    session = current_session
    lock = send_lock

    # Clear the input field
    message_entry.delete(0, "end")

    def send_worker():

        try:
            # Prevent simultaneous writes to the same socket
            with lock:

                if (
                    session != current_session
                    or connection_state != "connected"
                ):
                    return

                send_packet(
                    secure_socket,
                    {
                        "type": "message",
                        "text": message
                    }
                )

        except (OSError, ssl.SSLError, ProtocolError) as error:

            event_queue.put(
                ("network_error", session, str(error))
            )

            try:
                secure_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

            try:
                secure_socket.close()
            except OSError:
                pass

    threading.Thread(
        target=send_worker,
        daemon=True
    ).start()

# Disconnect functions
def disconnect_from_server():
    """Disconnect from the server in a background thread."""

    global connection_state, chat_ready

    if connection_state != "connected" or client_socket is None:
        return

    secure_socket = client_socket
    lock = send_lock
    session = current_session

    connection_state = "closing"
    chat_ready = False

    disconnect_button.configure(state="disabled")
    message_entry.configure(state="disabled")
    send_button.configure(state="disabled")

    def disconnect_worker():

        try:
            with lock:
                send_packet(
                    secure_socket,
                    {"type": "leave"}
                )

        except (OSError, ssl.SSLError, ProtocolError):
            pass

        finally:
            try:
                secure_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

            try:
                secure_socket.close()
            except OSError:
                pass

    threading.Thread(
        target=disconnect_worker,
        daemon=True
    ).start()

def close_application():
    """Close the application and release the socket."""

    global app_closing
    global current_session
    global connection_state
    global client_socket

    app_closing = True

    # Invalidate events from previous sessions
    current_session += 1

    connection_state = "closing"

    if client_socket is not None:

        try:
            client_socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

        try:
            client_socket.close()
        except OSError:
            pass

    root.destroy()

# User interface
# Main title
title_label = tk.Label(
    root,
    text="Secure Chat",
    font=("Helvetica", 22, "bold"),
    bg=BG_COLOR,
    fg=TEXT_COLOR
)
title_label.pack(pady=(20, 5))

subtitle_label = tk.Label(
    root,
    text="A secure group chat application using TLS",
    font=("Helvetica", 10),
    bg=BG_COLOR,
    fg=SECONDARY_COLOR
)
subtitle_label.pack(pady=(0, 20))

# Connection settings
connection_frame = tk.LabelFrame(
    root,
    text="Connection Settings",
    font=("Helvetica", 11, "bold"),
    bg=CARD_COLOR,
    fg=TEXT_COLOR,
    padx=15,
    pady=12
)
connection_frame.pack(
    fill="x",
    padx=25,
    pady=5
)

# Host
tk.Label(
    connection_frame,
    text="Host:",
    bg=CARD_COLOR,
    fg=TEXT_COLOR
).grid(
    row=0,
    column=0,
    padx=5,
    pady=8,
    sticky="w"
)

host_entry = ttk.Entry(
    connection_frame,
    width=20
)
host_entry.insert(0, DEFAULT_HOST)
host_entry.grid(
    row=0,
    column=1,
    padx=5,
    pady=8
)

# Port
tk.Label(
    connection_frame,
    text="Port:",
    bg=CARD_COLOR,
    fg=TEXT_COLOR
).grid(
    row=0,
    column=2,
    padx=5,
    pady=8,
    sticky="w"
)

port_entry = ttk.Entry(
    connection_frame,
    width=10
)
port_entry.insert(0, str(DEFAULT_PORT))
port_entry.grid(
    row=0,
    column=3,
    padx=5,
    pady=8
)

# Username
tk.Label(
    connection_frame,
    text="Username:",
    bg=CARD_COLOR,
    fg=TEXT_COLOR
).grid(
    row=0,
    column=4,
    padx=5,
    pady=8,
    sticky="w"
)

username_entry = ttk.Entry(
    connection_frame,
    width=18
)
username_entry.grid(
    row=0,
    column=5,
    padx=5,
    pady=8
)

# Connect button
connect_button = ttk.Button(
    connection_frame,
    text="Connect",
    style="Primary.TButton",
    command=connect_to_server
)
connect_button.grid(
    row=1,
    column=1,
    padx=5,
    pady=10
)

# Disconnect button
disconnect_button = ttk.Button(
    connection_frame,
    text="Disconnect",
    style="Secondary.TButton",
    state="disabled",
    command=disconnect_from_server
)
disconnect_button.grid(
    row=1,
    column=2,
    padx=5,
    pady=10
)

# Chat history
chat_frame = tk.LabelFrame(
    root,
    text="Chat History",
    font=("Helvetica", 11, "bold"),
    bg=CARD_COLOR,
    fg=TEXT_COLOR,
    padx=10,
    pady=10
)
chat_frame.pack(
    fill="both",
    expand=True,
    padx=25,
    pady=15
)

chat_display = tk.Text(
    chat_frame,
    wrap="word",
    font=("Helvetica", 11),
    bg=CARD_COLOR,
    fg=TEXT_COLOR,
    relief="flat",
    padx=10,
    pady=10,
    state="disabled"
)
chat_display.pack(
    side="left",
    fill="both",
    expand=True
)

scrollbar = ttk.Scrollbar(
    chat_frame,
    command=chat_display.yview
)
scrollbar.pack(
    side="right",
    fill="y"
)

chat_display.configure(
    yscrollcommand=scrollbar.set
)

# Message input
message_frame = tk.Frame(
    root,
    bg=BG_COLOR
)
message_frame.pack(
    fill="x",
    padx=25,
    pady=(0, 20)
)

message_entry = ttk.Entry(
    message_frame,
    font=("Helvetica", 11),
    state="disabled"
)
message_entry.pack(
    side="left",
    fill="x",
    expand=True,
    padx=(0, 10)
)

# Send button
send_button = ttk.Button(
    message_frame,
    text="Send",
    style="Primary.TButton",
    state="disabled",
    command=send_message
)
send_button.pack(side="right")

# Keyboard and window events
# Send messages using Enter
message_entry.bind(
    "<Return>",
    lambda event: send_message()
)

# Handle application closing
root.protocol(
    "WM_DELETE_WINDOW",
    close_application
)

# Start processing network events
root.after(
    100,
    process_event_queue
)

# Start the application
root.mainloop()
