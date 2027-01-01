import sys, unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from harmony import register_harmony, parse_tab, key_estimate, PROFILES
from editor import Effects, Event, batch


class Harmony(unittest.TestCase):
    def tool(self,name):
        return lambda fn:setattr(self,name,fn)

    def setUp(self):
        self.c=SimpleNamespace(current_song=None)
        register_harmony(self,self.c)

    def test_tab(self):
        self.assertEqual(parse_tab('1:12+2:8 - 2:7',2),[[(1,12),(2,8)],[],[(2,7)]])
        self.assertEqual(parse_tab('e|--12---|\nB|--8--7-|',2),[[(1,12),(2,8)],[(2,7)]])
        self.create_guitar_part(tab='1:1',apply=True)
        old=self.c.current_song
        with self.assertRaises(ValueError):
            self.create_guitar_part(tab='1:1+1:3',apply=True)
        self.assertIs(self.c.current_song,old)

    def test_analysis(self):
        self.assertEqual(key_estimate(PROFILES['major'])['name'],'C major')
        self.assertIsNone(key_estimate([0]*12))
        self.create_guitar_part(chords=['Am','G5','C','E7'],duration=4,apply=True)
        self.assertEqual(self.analyze_harmony()['bars'][0]['beats'],['Am','G5','C','E7'])
        for pattern in ('block','pedal','arpeggio'):
            self.create_guitar_part(chords=['F#5','Bb5'],pattern=pattern,tuning='drop_d')

    def test_slap_pop(self):
        self.create_guitar_part(tab='1:1 2:2',tuning='bass',apply=True)
        batch(self.c,0,[Event(measure_index=0,beat_index=i,string=i+1,fret=2,duration=8,
            effects=Effects(slap_pop=e)) for i,e in enumerate(('slapping','popping'))],True)
        beats=self.c.current_song.tracks[0].measures[0].voices[0].beats
        self.assertEqual([x.effect.slapEffect.name for x in beats[:2]],['slapping','popping'])

    @unittest.skipUnless(find_spec('music21'),'optional music21 unavailable')
    def test_music21(self):
        self.create_guitar_part(chords=['C','F','G','C'],duration=4,apply=True)
        result=self.analyze_harmony(engine='music21')
        self.assertIsNotNone(result['key'])
        self.assertEqual(result['bars'][0]['beats'],['C','F','G','C'])
        self.assertIsNone(result['bars'][0]['chord'])

    def test_changes_inside_beat(self):
        self.create_guitar_part(chords=['C','G'],duration=8,apply=True)
        bar=self.analyze_harmony()['bars'][0]
        self.assertIsNone(bar['chord'])
        self.assertIsNone(bar['beats'][0])
        self.assertEqual(bar['changes'],[{'tick':0,'chord':'C'},{'tick':480,'chord':'G'}])
        self.create_guitar_part(chords=['Am'],duration=1,apply=True)
        self.assertEqual(self.analyze_harmony()['bars'][0]['chord'],'Am')
