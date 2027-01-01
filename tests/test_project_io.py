from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.dom.minidom import parseString
from zipfile import ZipFile

from src.project_io import audio_features, staged, write_project


class ProjectTest(unittest.TestCase):
    def test_concurrent_writer_wins(self):
        with TemporaryDirectory() as folder:
            target = Path(folder) / "score.gp"
            with self.assertRaises(FileExistsError):
                with staged(target) as temp:
                    temp.write_bytes(b"ours")
                    self.assertFalse(target.exists())
                    target.write_bytes(b"theirs")
            self.assertEqual(target.read_bytes(), b"theirs")
            self.assertEqual(list(Path(folder).iterdir()), [target])

    def test_failed_validation_leaves_no_output(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "source.gp"
            target = Path(folder) / "result.gp"
            xml = b"<GPIF><Automation><Type>SyncPoint</Type></Automation></GPIF>"
            with ZipFile(source, "w") as archive:
                archive.writestr("Content/score.gpif", xml)
            doc = parseString(xml)
            self.assertEqual(audio_features(source, doc), ["audio sync points"])

            def reject(temp):
                self.assertFalse(target.exists())
                self.assertTrue(temp.exists())
                raise ValueError("bad score")

            with self.assertRaisesRegex(ValueError, "bad score"):
                write_project(source, target, doc, reject)
            self.assertEqual(list(Path(folder).iterdir()), [source])
