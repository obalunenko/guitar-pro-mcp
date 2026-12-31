import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import guitarpro.models as g

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from controllers.guitar_pro.file_operations import FileOperationsController


class LegacySave(unittest.TestCase):
    def test_save(self):
        c = FileOperationsController()
        c.current_song = g.Song()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "song.gp5"
            c.save_file(path)
            original = path.read_bytes()
            with patch("controllers.guitar_pro.file_operations.write", side_effect=IOError):
                with self.assertRaises(IOError):
                    c.save_file(path)
            v = c.current_song.tracks[0].measures[0].voices[0]
            b = g.Beat(v)
            v.beats.append(b)
            b.notes = [g.Note(b, string=1), g.Note(b, string=1)]
            with self.assertRaises(ValueError):
                c.save_file(path)
            self.assertEqual(path.read_bytes(), original)

    def test_only_program_changes_reset_rse(self):
        from controllers.guitar_pro.track_operations import TrackOperationsController
        c = TrackOperationsController()
        c.current_song = g.Song()
        t = c.current_song.tracks[0]
        t.useRSE = True
        original = t.rse
        c.set_track_properties(0, name="Lead")
        self.assertIs(t.rse, original)
        c.set_track_properties(0, instrument=(t.channel.instrument + 1) % 128)
        self.assertFalse(t.useRSE)
        self.assertIsNot(t.rse, original)
