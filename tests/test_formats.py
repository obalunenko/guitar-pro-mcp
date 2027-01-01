import sys
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

import guitarpro
import mido

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from formats import midi_part


class MidiImport(unittest.TestCase):
    def test_chord_crosses_bar(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/'notes.mid'
            file=mido.MidiFile(ticks_per_beat=480)
            t=file.add_track()
            for pitch in [45,52]:
                t.append(mido.Message('note_on',note=pitch))
            for pitch in [45,52]:
                t.append(mido.Message('note_off',note=pitch,time=2160 if pitch==45 else 0))
            file.save(path)
            song=midi_part(path,0,[64,59,55,50,45,40])
            out=str(path.with_suffix('.gp5'))
            guitarpro.write(song,out)
            bars=guitarpro.parse(out).tracks[0].measures
            self.assertEqual(len(bars),2)
            notes=bars[1].voices[0].beats[0].notes
            self.assertEqual(sorted(n.realValue for n in notes),[45,52])
            self.assertTrue(all(n.type.name=='tie' for n in notes))
