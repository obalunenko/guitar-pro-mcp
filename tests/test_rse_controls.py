import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from rse_engine import CHANNELS, CONTROLS, patch_controls


class NamedControlsTest(unittest.TestCase):
    def test_each_name_changes_only_its_own_slot(self):
        for effect_id, names in CONTROLS.items():
            self.assertEqual(len(names), len(set(names)))
            for i, name in enumerate(names):
                with self.subTest(effect_id=effect_id, name=name):
                    values = ['0'] * len(names)
                    expected = values.copy()
                    expected[i] = '1.0'
                    self.assertEqual(patch_controls(effect_id, values, {name: 1.0}), expected)
                    self.assertEqual(values, ['0'] * len(names))
                    if name == 'channel':
                        self.assertIn(effect_id, CHANNELS)

    def test_unknown_layout_retains_indexed_access_only(self):
        for key in ('Unknown', 'A06_StackBritishStack'):
            with self.assertRaises(ValueError):
                patch_controls(key, ['0','0'], {'gain': 1.0})
            self.assertEqual(patch_controls(key, ['0','0'], {'1': 1.0}), ['0','1.0'])

    def test_amp_specific_positions(self):
        for key, slot in [('A06_StackBritishStack', 3), ('A05_StackBritishVintage', 2),
                          ('A10_StackClassic', 4), ('A04_ComboEddie', 3)]:
            result = patch_controls(key, ['0'] * len(CONTROLS[key]), {'middle': 0.7})
            self.assertEqual(result.index('0.7'), slot)
