# Test Certificate Setup

The server uses a self-signed test certificate. Clients trust that one certificate
directly and still verify the hostname, so the certificate's Subject Alternative
Name (SAN) must contain every name or IP address clients use to reach the server.

| File | Who gets it |
|---|---|
| `certs/server.crt` (public) | server **and every client** |
| `certs/server.key` (private) | **server only**, never share or commit it |

## 1. Generate the certificate

Run from the project root. Replace `192.168.68.103` with the real IP of the computer
running the server (add one `IP:` entry per address or `DNS:` entry per name used
in the demo).

```
mkdir certs
openssl req -x509 -newkey rsa:2048 -nodes -keyout certs/server.key -out certs/server.crt -days 365 -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:192.168.68.103"
```

Windows: if `openssl` is not recognised, use the copy that ships with Git for Windows:

```
& "C:\Program Files\Git\usr\bin\openssl.exe" req -x509 -newkey rsa:2048 -nodes -keyout certs/server.key -out certs/server.crt -days 365 -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:192.168.68.103"
```

## 2. Check the SAN entries

```
openssl x509 -in certs/server.crt -noout -ext subjectAltName
```

Expected output:

```
X509v3 Subject Alternative Name:
    DNS:localhost, IP Address:127.0.0.1, IP Address:192.168.68.103
```

## 3. Distribute

- Keep `certs/server.key` only on the server computer.
- Send `certs/server.crt` to the other team members (chat, USB, shared drive). It is public.
- Add this to `.gitignore` so the key is never committed:

```
certs/server.key
```

## 4. How clients use it

Clients load the certificate as their trust anchor and connect using a name or IP
that appears in the SAN:

```python
ctx = ssl.create_default_context(cafile="certs/server.crt")
sock = ctx.wrap_socket(raw_socket, server_hostname="192.168.68.103")
```

Never set `check_hostname = False` or `verify_mode = ssl.CERT_NONE`.

## 5. Troubleshooting

| Error on the client | Cause | Fix |
|---|---|---|
| `Hostname mismatch, certificate is not valid for '...'` | The name/IP the client typed is not in the SAN | Regenerate with that name/IP in `-addext`, redistribute `server.crt` |
| `certificate verify failed: self-signed certificate` | Client does not have the right `server.crt` | Copy the current `server.crt` to the client |
| Worked yesterday, fails today on another network | Server's IP changed | Regenerate with the new IP and redistribute |
| `FileNotFoundError` on the server | `certs/` missing or wrong working directory | Run `python server.py` from the project root |

Any time the certificate is regenerated, every client needs the new `server.crt`.

## 6. Demo-day checklist

The server's IP can change between networks (home, lab, Wi-Fi), so redo this on demo day:

1. On the server computer, run `ipconfig` and note the IPv4 Address.
2. Regenerate the certificate with that IP in the `-addext` line (step 1).
3. Check the SAN (step 2).
4. Send the new `certs/server.crt` to every client computer (never the key).
5. Restart `server.py`, then have each client connect using exactly that IP.
