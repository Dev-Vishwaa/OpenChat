import socket
import ssl
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from public_web import destination, fetch_public


def answer(*ips):
    return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 443)) for ip in ips]


class PublicWebTests(TestCase):
    def test_mixed_and_nonpublic_addresses_rejected_before_connection(self):
        for ips in [
            ("93.184.216.34", "10.0.0.1"),
            ("::1",),
            ("127.0.0.1",),
            ("224.0.0.1",),
        ]:
            with (
                patch("socket.getaddrinfo", return_value=answer(*ips)),
                self.assertRaises(ValueError),
            ):
                destination("https://fixture.example/test")
        with self.assertRaises(ValueError):
            destination("file:///example")

    def test_pin_revalidation_and_bounded_reads(self):
        with (
            patch("socket.getaddrinfo", return_value=answer("93.184.216.34")),
            patch("public_web.urllib3.HTTPSConnectionPool") as pool,
        ):
            response = pool.return_value.urlopen.return_value
            response.status = 200
            response.headers = {"Content-Type": "text/html"}
            response.read1.side_effect = [b"hello", b""]
            self.assertEqual(fetch_public("https://fixture.example").body, b"hello")
            self.assertEqual(pool.call_args.args[0], "93.184.216.34")
            self.assertEqual(pool.call_args.kwargs["ssl_context"].verify_mode, ssl.CERT_REQUIRED)
            self.assertEqual(pool.call_args.kwargs["assert_hostname"], "fixture.example")
            self.assertEqual(
                pool.call_args.kwargs["server_hostname"], "fixture.example"
            )
            response.read1.side_effect = [b"abcd"]
            with self.assertRaises(ValueError):
                fetch_public("https://fixture.example", 3)
        with (
            patch(
                "socket.getaddrinfo",
                side_effect=[answer("93.184.216.34"), answer("192.168.1.1")],
            ),
            patch("public_web.urllib3.HTTPSConnectionPool") as pool,
        ):
            response = pool.return_value.urlopen.return_value
            response.status, response.headers = (
                302,
                {"Location": "https://other.example"},
            )
            with self.assertRaises(ValueError):
                fetch_public("https://fixture.example")
            self.assertEqual(pool.call_count, 1)
