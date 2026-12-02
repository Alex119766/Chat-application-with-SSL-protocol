import json

MAX_PACKET_BYTES = 64 * 1024

class ProtocolError(ValueError):
    """Raised when a packet violates the communication protocol."""
    pass

def send_packet(sock, packet): #sock"conection" & packet"dictionary that we want to transmit"
    if not isinstance(packet, dict):
        raise ProtocolError("Packet must be a dictionary")

    try:
        json_text = json.dumps(
            packet,
            ensure_ascii=False,
            allow_nan=False
        )
        packet_bytes = (json_text + "\n").encode("utf-8")
    except (ValueError, TypeError) as error:
        raise ProtocolError("Packet cannot be encoded as JSON UTF-8") from error
    
    if len(packet_bytes) > MAX_PACKET_BYTES:
        raise ProtocolError("Packet exceeds the maximum allowed size")

    sock.sendall(packet_bytes)

def reject_constant(value):
    raise ProtocolError(f"Invalid JSON constant: {value}")

def receive_packets(sock):
    buffer = b""

    while True:
            chunk = sock.recv(4096)

            if not chunk:
                if buffer:
                    raise ProtocolError("Connection closed with an incomplete packet")
                return

            buffer += chunk

            while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    
                    if len(line) + 1 > MAX_PACKET_BYTES: #adding 1 bc we removed "\n"
                        raise ProtocolError("Packet exceeds the maximum allowed size")
                    
                    try:
                        json_text = line.decode("utf-8")
                        packet = json.loads(json_text, parse_constant=reject_constant)
                    except (UnicodeDecodeError, json.JSONDecodeError) as error:
                        raise ProtocolError("Invalid UTF-8 or JSON packet") from error

                    if not isinstance(packet,dict):
                         raise ProtocolError("Packet must be a dictionary")
                    
                    yield packet #instead of return, this one continues from where it ended, pausing the function
                    #to not lose buffer
            
            if len(buffer) >= MAX_PACKET_BYTES:
                raise ProtocolError("Packet exceeds the maximum allowed size")


