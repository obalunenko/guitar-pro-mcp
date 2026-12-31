import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import install


class Installation(unittest.TestCase):
    def test_custom_registration_is_protected(self):
        server = {"name": "guitar-pro", "enabled": True, "transport": {
            "type": "stdio", "command": "python", "args": ["guitar_pro_stdio.py"],
            "env": {"CUSTOM": "keep"}}}
        with patch.object(install, "read", side_effect=[json.dumps([server]), json.dumps(server)]):
            with self.assertRaises(SystemExit):
                install.current()

    def test_failed_registration_keeps_rollback(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            previous = home / "previous.json"
            previous.write_text("saved")
            entry = dict(command=install.sys.executable, args=[__file__], env={})
            with patch.object(install, "HOME", home), patch.object(install, "PREVIOUS", previous), \
                    patch.object(install, "run", side_effect=OSError):
                with self.assertRaises(OSError):
                    install.activate(entry, entry)
                self.assertEqual(previous.read_text(), "saved")

    def test_template_follows_registered_checkout(self):
        with TemporaryDirectory() as tmp, patch.dict(install.os.environ, {"GP8_TEMPLATE": ""}):
            template = Path(tmp) / "src/template.gp"
            template.parent.mkdir()
            template.touch()
            old = dict(args=[str(Path(tmp) / "guitar_pro_stdio.py")], env={})
            self.assertEqual(install.template(old), template)
