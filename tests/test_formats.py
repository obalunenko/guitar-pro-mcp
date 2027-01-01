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

    def test_unison_channels_and_track_padding(self):
        from formats import midi_tracks
        for ticks in (120, 480, 2160):
            with self.subTest(ticks=ticks), TemporaryDirectory() as folder:
                path = Path(folder)/'test.mid'
                midi = mido.MidiFile(ticks_per_beat=480)
                for channels, length, pitch in [([0,1], ticks, 64), ([2], 2400, 28)]:
                    track = midi.add_track()
                    for ch in channels:
                        track.append(mido.Message('note_on', channel=ch, note=pitch))
                    for j,ch in enumerate(channels):
                        track.append(mido.Message('note_off', channel=ch, note=pitch, time=0 if j else length))
                midi.save(path)
                song = midi_tracks(path, [0,1], [[64,59,55,50,45,40],[43,38,33,28]])
                out = str(path.with_suffix('.gp5'))
                guitarpro.write(song, out)
                a,b = guitarpro.parse(out).tracks
                self.assertEqual([len(t.measures) for t in (a,b)], [2,2])
                self.assertEqual(b.measures[0].voices[0].beats[0].notes[0].realValue,28)
                beats = [beat for m in a.measures for beat in m.voices[0].beats]
                for j,beat in enumerate(beats[:ticks//120]):
                    self.assertEqual([n.realValue for n in beat.notes], [64,64])
                    self.assertEqual(len({n.string for n in beat.notes}),2)
                    self.assertTrue(all(n.type.name == ('tie' if j else 'normal') for n in beat.notes))
