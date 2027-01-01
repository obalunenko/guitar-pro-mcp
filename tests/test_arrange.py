import sys, unittest
from pathlib import Path
from types import SimpleNamespace
import guitarpro.models as g
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from arrange import register_arrange
from editor import Event, apply_event


class Arrangement(unittest.TestCase):
    def tool(self,name):
        return lambda fn:setattr(self,name,fn)

    def setUp(self):
        self.c=SimpleNamespace(current_song=g.Song())
        register_arrange(self,self.c)
        t=self.c.current_song.tracks[0]
        for i in (1,2):
            apply_event(t,Event(measure_index=0,beat_index=0,string=i,fret=4),False)

    def test_split_and_restore(self):
        self.arrange_track('split')
        self.arrange_track('move',track_index=1,target=0)
        b=self.c.current_song.tracks[0].measures[0].voices[0].beats[0]
        self.assertEqual(sorted(n.string for n in b.notes),[1,2])
        self.assertTrue(all(n.beat is b for n in b.notes))

    def test_collision_rolls_back(self):
        self.arrange_track('duplicate')
        old=self.c.current_song
        with self.assertRaises(ValueError):
            self.arrange_track('move',target=1)
        self.assertIs(self.c.current_song,old)

    def test_rhythm_and_copy(self):
        self.arrange_track('rhythm')
        t=lambda:self.c.current_song.tracks[1].measures[0].voices[0].beats[0]
        self.assertEqual(t().status,g.BeatStatus.rest)
        self.arrange_track('copy',target=1)
        self.assertEqual(len(t().notes),2)
