import sys
from pathlib import Path
import unittest
import wave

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

    def test_first_beat_preserves_leading_silence(self):
        t = np.arange(RATE * 12) / RATE
        for delay in (0, .17, .49, .80):
            with self.subTest(delay=delay):
                x = t - delay
                signal = np.where(x >= 0, np.sin(2*np.pi*440*x)*np.exp(-12*(x % .5)), 0)
                result = analyze(signal, key_estimate)
                self.assertAlmostEqual(result['first_beat'], delay, delta=.012)
                self.assertAlmostEqual(result['bar_seconds'][1], delay + 2, delta=.015)

    def test_silence(self):
        with self.assertRaises(ValueError):
            analyze(np.zeros(RATE*5),key_estimate)

    def test_mp3_with_bundled_ffmpeg_on_mac(self):
        import subprocess
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import imageio_ffmpeg
        from audio_analysis import decode

        binary = imageio_ffmpeg.get_ffmpeg_exe()
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'pulse.mp3'
            x = np.arange(RATE * 8) / RATE
            signal = np.sin(2 * np.pi * 440 * x) * np.exp(-12 * (x % .5))
            subprocess.run([binary, '-v', 'error', '-f', 's16le', '-ar', str(RATE),
                            '-ac', '1', '-i', 'pipe:0', str(path)],
                           input=(signal * 15000).astype('<i2').tobytes(), check=True)
            with patch('audio_analysis.shutil.which',
                       side_effect=lambda name: '/usr/bin/afconvert' if name=='afconvert' else None), \
                    patch('imageio_ffmpeg.get_ffmpeg_exe', return_value=binary):
                result = analyze(decode(path), key_estimate)
            self.assertAlmostEqual(result['bpm'], 120, delta=1)
            wav = path.with_suffix('.wav')
            with wave.open(str(wav), 'wb') as out:
                out.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
                out.writeframes((signal * 15000).astype('<i2').tobytes())
            reference = analyze(decode(wav), key_estimate)
            self.assertEqual(len(reference['bar_seconds']), 4)
            self.assertEqual(reference['first_beat'], 0)
            self.assertEqual(result['first_beat'], 0)
            self.assertIsNone(result['key'])
            np.testing.assert_allclose(result['bar_seconds'], reference['bar_seconds'], atol=.01)

    def test_pulse_does_not_lock_to_half_speed(self):
        t = np.arange(12*RATE)/RATE
        for bpm in (55, 72, 90, 120, 138, 150, 180, 200):
            with self.subTest(bpm=bpm):
                envelope = np.where(t >= .2, np.exp(-22*((t-.2) % (60/bpm))), 0.)
                result = analyze(envelope*np.sin(2*np.pi*440*t), key_estimate)
                self.assertAlmostEqual(result['bpm'], bpm, delta=.5)
                self.assertAlmostEqual(result['first_beat'], .2, delta=.015)
                self.assertIsNone(result['key'])

class SectionHints(unittest.TestCase):
    def test_requires_recurrence_and_energy_contrast(self):
        from audio_analysis import section_hints
        for level, expected in [(1.1,[None]*4),(2,['verse','chorus']*2)]:
            sections = [dict(seconds=i,pattern=i%2+1) for i in range(4)]
            section_hints(sections,np.repeat([1.,level,1.,level],RATE))
            self.assertEqual([s['role_hint'] for s in sections],expected)
            self.assertEqual(sections[-1]['end_seconds'],4.)
