"""Local tests of the launcher. No USB device or provider is accessed."""
import contextlib
import hashlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from android import connect as client


class AndroidCompanion(unittest.TestCase):
    def test_apk_hash(self):
        if not client.APK.is_file():
            self.skipTest("OpenChat.apk is distributed via GitHub Releases")
        expected=(client.HERE/"OpenChat.apk.sha256").read_text("ascii").split()[0]
        self.assertEqual(hashlib.sha256(client.APK.read_bytes()).hexdigest(),expected)

    def test_one_authorized_device(self):
        self.assertEqual(client.select_device("List of devices attached\nemulator-5554\tdevice\n"),"emulator-5554")
        for invalid in ("", "a\tdevice\nb\tdevice", "a\toffline", "a\tunauthorized", "192.0.2.1:5555\tdevice"):
            with self.assertRaises(RuntimeError):
                client.select_device(invalid)

    def test_shell_input_uses_lf_and_private_environment(self):
        with tempfile.TemporaryDirectory(dir=client.HERE) as folder, patch.object(client,"HERE",Path(folder)), \
                patch.object(client.subprocess,"run",return_value=subprocess.CompletedProcess([],0,b"ok")) as start:
            client.adb("shell", "-T", "sh", script="echo test\n")
            self.assertEqual(start.call_args.kwargs["input"],b"echo test\n")
            self.assertNotIn("NEMOTRON_API_KEY",start.call_args.kwargs["env"])
            self.assertNotIn("echo test",str(start.call_args.args))

    def exercise(self, *, conflict=False, failure=False, disconnect=False):
        self.calls=[]
        payload="t"*43
        def usb(*args,**kwargs):
            self.calls.append(args)
            if args==("devices",):return "List of devices attached\nphone\tdevice"
            if args==("kill-server",):return ""
            self.assertEqual(args[:2],("-s","phone"))
            command=args[2:]
            if command==("reverse","--list"):
                if conflict:return "UsbFfs tcp:8000 tcp:9000"
                return "UsbFfs tcp:5187 tcp:5187\nUsbFfs tcp:2456 tcp:2456"
            if command==("shell","pm","path","com.brave.browser"):return "package:brave"
            if command[0]=="install":
                self.assertEqual(command[1:],("-r",str(client.APK)))
                return "Success"
            if command==("shell","-T","sh"):
                self.assertNotIn(payload,str(args))
                self.assertTrue(kwargs["script"].endswith("--es launch "+payload+"\n"))
                return "failed" if failure else "Status: ok"
            if command[0]=="reverse":return ""
            self.fail("Unexpected command")
        with tempfile.TemporaryDirectory() as tools:
            fake_adb=Path(tools)/"adb.exe"
            fake_adb.write_bytes(b"")
            fake_apk=Path(tools)/"OpenChat.apk"
            fake_apk.write_bytes(b"apk")
            fake_sha=Path(tools)/"OpenChat.apk.sha256"
            fake_sha.write_text(hashlib.sha256(b"apk").hexdigest()+"  OpenChat.apk\n",encoding="ascii")
            with patch.object(client,"ADB",fake_adb), \
                    patch.object(client,"APK",fake_apk), \
                    patch.object(client,"HERE",Path(tools)), \
                    patch.object(client,"adb",usb),patch.object(client,"ready_server",return_value="local"), \
                    patch.object(client.local_session,"launch_url",return_value="http://127.0.0.1:8000/login#launch="+payload), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                client.connect(disconnect)
                self.assertNotIn(payload,output.getvalue())

    def test_install_and_existing_tunnel(self):
        self.exercise()
        self.assertIn(("-s","phone","reverse","--no-rebind","tcp:8000","tcp:8000"),self.calls)
        self.assertEqual(1,sum("--no-rebind" in call for call in self.calls))

    def test_conflict_does_not_change_phone(self):
        with self.assertRaises(RuntimeError): self.exercise(conflict=True)
        self.assertEqual(len(self.calls),2)

    def test_failed_launch_rolls_back_new_forward_only(self):
        with self.assertRaises(RuntimeError): self.exercise(failure=True)
        self.assertEqual([call[-1] for call in self.calls if "--remove" in call],["tcp:8000"])

    def test_disconnect_keeps_other_mappings(self):
        self.exercise(disconnect=True)
        self.assertEqual([call[-1] for call in self.calls if "--remove" in call],["tcp:5187"])
        self.assertFalse(any("install" in call for call in self.calls))


if __name__ == "__main__":
    unittest.main()
