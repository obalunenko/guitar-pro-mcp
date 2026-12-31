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
