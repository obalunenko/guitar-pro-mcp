from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys, unittest
import guitarpro as gp
import guitarpro.models as g
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from interchange import export_part, read_part, Part


class MusicXML(unittest.TestCase):
    def test_roundtrip(self):
        song=g.Song()
        t=song.tracks[0]
        t.strings.append(g.GuitarString(7,35))
        a,b=t.measures[0].voices
        for i in range(3):
            x=g.Beat(a,duration=g.Duration(8,False,g.Tuplet(3,2)),status=g.BeatStatus.normal)
            x.notes=[g.Note(x,string=7,value=2,type=g.NoteType.normal if not i else g.NoteType.tie)]
            a.beats.append(x)
        a.beats.append(g.Beat(a,duration=g.Duration(2,True),status=g.BeatStatus.rest))
        y=g.Beat(b,duration=g.Duration(1),status=g.BeatStatus.normal)
        y.notes=[g.Note(y,string=i,value=1,type=g.NoteType.normal) for i in (1,2)]
        b.beats.append(y)
        p=Part(SimpleNamespace(current_song=song),0)
        with TemporaryDirectory() as folder:
            xml=Path(folder)/'test.musicxml'
            export_part(p,xml)
            legacy=Path(folder)/'test.gp5'
            gp.write(read_part(xml,0),str(legacy))
            q=Part(SimpleNamespace(current_song=gp.parse(str(legacy))),0)
            self.assertEqual(q.open,p.open)
            self.assertEqual([b.data() for b in q.frames],[b.data() for b in p.frames])
            with self.assertRaises(FileExistsError):
                export_part(p,xml)

    def test_compressed_articulations(self):
        song = g.Song()
        voice = song.tracks[0].measures[0].voices[0]
        beat = g.Beat(voice,duration=g.Duration(1),status=g.BeatStatus.normal)
        voice.beats.append(beat)
        note = g.Note(beat,string=1,value=3,type=g.NoteType.normal)
        beat.notes.append(note)
        attrs = ('hammer','letRing','ghostNote','accentuatedNote','staccato')
        for attr in attrs:
            setattr(note.effect,attr,True)
        with TemporaryDirectory() as folder:
            path = Path(folder)/'score.mxl'
            export_part(Part(SimpleNamespace(current_song=song),0),path)
            loaded = read_part(path,0)
            restored = loaded.tracks[0].measures[0].voices[0].beats[0].notes[0]
            self.assertTrue(all(getattr(restored.effect,k) for k in attrs))
