import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from fretboard import Frame, Hit, solve, issues


class Positions(unittest.TestCase):
    def test_positions(self):
        b=Frame(0,0,0,0,960,[Hit(1,1,65),Hit(2,12,71)])
        self.assertEqual(issues([b],6,5,7)[0]["kind"],"stretch")
        tuning=[64,59,55,50,45,40]
        for mode in ["phrase_aware","stay_in_position","lowest_string","highest_string","lowest_fret"]:
            shape=solve([b],tuning,24,mode)[0]
            self.assertEqual(len(set(s for s,f in shape)),2)
            self.assertEqual([tuning[s-1]+f for s,f in shape],[65,71])
        with self.assertRaises(ValueError):
            solve([b],[70],12,"lowest_fret")
