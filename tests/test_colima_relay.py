"""Run the guest helper locally via a stand-in for docker exec."""
import os
import socket
import sys
import unittest
from unittest.mock import patch

from scripts import colima_relay as bridge


CID = "a" * 64
CLI = [sys.executable, "-I", "-S", "-c", """
import os, sys
assert sys.argv[1:5] == ["exec", "-i", "a"*64, "python3"]
os.execv(sys.executable, [sys.executable, *sys.argv[5:]])
"""]
ADDR = "127.0.0.1"


def receive(sock):
    return b"".join(iter(lambda: sock.recv(65536), b""))


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.service = self.enterContext(socket.create_server((ADDR, 0)))
        self.service.settimeout(5)
        self.guest = self.service.getsockname()[1]

    def connect(self, port):
        return self.enterContext(socket.create_connection((ADDR, port), timeout=5))

    def accept(self):
        peer, addr = self.service.accept()
        self.enterContext(peer)
        self.assertEqual(addr[0], ADDR)
        peer.settimeout(5)
        return peer

    def test_client_half_close(self):
        data = bytes(range(256)) * 512
        with bridge.relay(CLI, CID, 0, self.guest) as port:
            client = self.connect(port)
            peer = self.accept()
            client.sendall(data)
            client.shutdown(socket.SHUT_WR)
            self.assertEqual(receive(peer), data)
            peer.sendall(data[::-1])
            peer.shutdown(socket.SHUT_WR)
            self.assertEqual(receive(client), data[::-1])

    def test_guest_half_close(self):
        with bridge.relay(CLI, CID, 0, self.guest) as port:
            client = self.connect(port)
            peer = self.accept()
            peer.sendall(b"ready")
            peer.shutdown(socket.SHUT_WR)
            self.assertEqual(receive(client), b"ready")
            client.sendall(b"after FIN")
            client.shutdown(socket.SHUT_WR)
            self.assertEqual(receive(peer), b"after FIN")

    def test_cap_and_exception_cleanup(self):
        # Supply a framed PID and keep the CLI alive through context exit.
        cli = [sys.executable, "-I", "-S", "-c", """
import os, time
os.write(1, b'\\x00\\x04' + os.getpid().to_bytes(4, 'big'))
time.sleep(30)
"""]
        with patch.object(bridge, "_LIMIT", 1), self.assertRaisesRegex(ValueError, "stop"):
            with bridge.relay(cli, CID, 0, self.guest) as port:
                client = self.connect(port)
                pid = int.from_bytes(client.recv(4, socket.MSG_WAITALL), "big")
                self.assertGreater(pid, 0)
                self.assertEqual(self.connect(port).recv(1), b"")
                raise ValueError("stop")
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertEqual(client.recv(1), b"")
        with self.assertRaises(ConnectionRefusedError):
            self.connect(port)

    def test_bind_failure_is_synchronous(self):
        with self.assertRaises(OSError), bridge.relay(CLI, CID, self.guest, self.guest):
            self.fail("busy port accepted")
