import socket
import ssl
import threading

from protocol import send_packet, receive_packets

HOST = "127.0.0.1"
PORT = 5000

CERTIFICATE = "certs/server.crt"
PRIVATE_KEY = "certs/server.key"

def handle_client(client_socket):
    try:
        print("Client connected securely.")

        for packet in receive_packets(client_socket):
            packet_type = packet.get("type")

            if packet_type == "join":
                username = packet.get("username", "")

                send_packet(client_socket, {
                    "type": "welcome",
                    "username": username
                })

                send_packet(client_socket, {
                    "type": "history",
                    "messages": []
                })

                print(f"{username} joined the chat.")

            elif packet_type == "message":
                print("Message received:", packet.get("text"))

                send_packet(client_socket, {
                    "type": "message",
                    "id": "test-message",
                    "username": "Test Server",
                    "text": packet.get("text", ""),
                    "timestamp": "2026-12-03 13:00:00"
                })

            elif packet_type == "leave":
                print("Client disconnected.")
                break

    except (OSError, ssl.SSLError, ValueError) as error:
        print("Client error:", error)

    finally:
        client_socket.close()

def start_server():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(CERTIFICATE, PRIVATE_KEY)

    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

    server_socket.bind((HOST, PORT))
    server_socket.listen()

    print(f"Test TLS server listening on {HOST}:{PORT}")

    try:
        while True:
            connection, address = server_socket.accept()

            try:
                secure_connection = context.wrap_socket(
                    connection,
                    server_side=True
                )

                thread = threading.Thread(
                    target=handle_client,
                    args=(secure_connection,),
                    daemon=True
                )
                thread.start()

            except ssl.SSLError as error:
                print("TLS handshake failed:", error)
                connection.close()

    except KeyboardInterrupt:
        print("\nTest server stopped.")

    finally:
        server_socket.close()

if __name__ == "__main__":
    start_server()
