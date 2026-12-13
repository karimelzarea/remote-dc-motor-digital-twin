import socket
import threading
import time
import unittest
from net.protocol import encode_message, TCPFrameDecoder
from net.tcp_link import TCPLink, TCPServerLink, TCPLinkError, TCPTimeout

class TCPLinkTests(unittest.TestCase):
    def test_multi_message_framing_and_echo(self):
        ready = threading.Event()
        port_holder = {}
        errors = []
        def server_worker():
            try:
                srv = TCPServerLink('127.0.0.1', 0, timeout=2)
                srv.start()
                port_holder['port'] = srv._listener.getsockname()[1]
                ready.set()
                srv.accept()
                for _ in range(3):
                    msg = srv.receive()
                    srv.send(msg)
                srv.close()
            except Exception as exc:
                errors.append(exc); ready.set()
        thread = threading.Thread(target=server_worker, daemon=True)
        thread.start(); self.assertTrue(ready.wait(2))
        self.assertFalse(errors)
        link = TCPLink('127.0.0.1', port_holder['port'], timeout=2)
        link.connect()
        messages = [
            {'type':'cmd','seq':i,'t_send':float(i),'u':1.0*i,'mode':'speed'}
            for i in range(1,4)
        ]
        for msg in messages: link.send(msg)
        received = [link.receive() for _ in range(3)]
        self.assertEqual(received, messages)
        link.close(); thread.join(2)
        self.assertFalse(errors)

    def test_decoder_skips_bad_line_and_keeps_next_frame(self):
        decoder = TCPFrameDecoder()
        good = {'type':'cmd','seq':1,'t_send':1.0,'u':2.0,'mode':'speed'}
        frames = decoder.feed(b'{bad json}\n' + encode_message(good))
        self.assertEqual(frames, [good])


    def test_receive_timeout_keeps_client_connected(self):
        ready = threading.Event()
        port_holder = {}
        errors = []

        def server_worker():
            try:
                srv = TCPServerLink('127.0.0.1', 0, timeout=0.05)
                srv.start()
                port_holder['port'] = srv._listener.getsockname()[1]
                ready.set()
                srv.accept()
                time.sleep(0.2)
                srv.close()
            except Exception as exc:
                errors.append(exc)
                ready.set()

        thread = threading.Thread(target=server_worker, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(2))
        self.assertFalse(errors)

        link = TCPLink('127.0.0.1', port_holder['port'], timeout=0.05)
        link.connect()
        try:
            with self.assertRaises(TCPTimeout):
                link.receive()
            self.assertTrue(link.connected)
        finally:
            link.close()
            thread.join(2)
        self.assertFalse(errors)

    def test_send_without_connection_fails_cleanly(self):
        link = TCPLink('127.0.0.1', 1)
        with self.assertRaises(TCPLinkError):
            link.send({'type':'cmd','seq':1,'t_send':1.0,'u':2.0,'mode':'speed'})

if __name__ == '__main__':
    unittest.main()
