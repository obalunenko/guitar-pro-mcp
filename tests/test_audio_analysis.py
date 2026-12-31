import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from audio_analysis import RATE, analyze
from harmony import key_estimate


class AudioTest(unittest.TestCase):
    def test_pulse_and_pitch_classes(self):
        x=np.arange(RATE*8)/RATE
        signal=sum(np.sin(2*np.pi*f*x) for f in [261.63,329.63,392])*np.exp(-8*(x%.5))
        result=analyze(signal,key_estimate)
        self.assertAlmostEqual(result['bpm'],120,delta=1)
        self.assertEqual(result['chords'][0]['chord'],'C')
        self.assertEqual(len(result['bar_seconds']),4)

    def test_silence(self):
        with self.assertRaises(ValueError):
            analyze(np.zeros(RATE*5),key_estimate)
