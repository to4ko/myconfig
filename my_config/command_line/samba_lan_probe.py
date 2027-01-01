import socket
import sys


def address_present(address):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((address, 0))
        except OSError:
            return False
        return True


def listening(address):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(2)
        try:
            return sock.connect_ex((address, 445)) == 0
        except OSError:
            return False


def probe_status(address):
    if not address_present(address):
        return "network_unavailable"
    loopback = listening("127.0.0.1")
    lan = listening(address)
    if lan:
        return "ready"
    if loopback:
        return "loopback_only"
    return "unavailable"


if __name__ == "__main__":
    address = next((ip for ip in sys.argv[1:] if address_present(ip)), None)
    print(probe_status(address) if address else "network_unavailable")
