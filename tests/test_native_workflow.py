import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import mido
import numpy as np

SRC = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(SRC))
import audio_analysis
import formats
import gp8
import history
import interchange
import media
import rse_engine
from harmony import key_estimate
from types import SimpleNamespace


class Registry:
    def tool(self):
        def register(fn):
            setattr(self, fn.__name__, fn)
            return fn
        return register


class Workflow(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(patch.dict(os.environ, GP_MCP_HOME=directory.name))
        os.environ.pop('GP8_TEMPLATE', None)
        self.enterContext(patch.object(gp8, 'TEMPLATE', self.root/'missing.gp'))
        self.m = Registry()
        gp8.register_gp8(self.m)
        rse_engine.register_engine(self.m)

    def create(self, tied=False):
        path = str(self.root/'score.gp')
        notes = [gp8.Note8(string=2, fret=5, tie=tie if tied else None)
                 for tie in ('start','end')]
        self.m.create_gp8_score(path, [[gp8.Beat8(duration=1, notes=[n])] for n in notes],
                                tempo=120, numerator=4, title='Check & test')
        return path

    def test_template_free_tie_and_rse(self):
        path = self.create(True)
        out = str(self.root/'edit.gp')
        self.m.edit_gp8_notes(path, out, [gp8.Change(measure=1, beat=0, string=2,
                                                      fret=8, new_string=3)], track_index=0)
        info = gp8.Score(out).describe(0,0,2)
        self.assertEqual([(b['notes'][0]['string'],b['notes'][0]['fret'])
                          for b in info['beats']], [(3,8),(3,8)])
        for model in rse_engine.AMPLIFIERS:
            self.m.set_gp8_amp(out, str(self.root/(model+'.gp')), amp_id=model)

    def test_native_sound_copy_and_fractional_switch(self):
        path = self.create()
        amp = str(self.root/'amp.gp')
        copied = str(self.root/'sounds.gp')
        out = str(self.root/'automation.gp')
        self.m.set_gp8_amp(path, amp, amp_id='A07_StackRecti', controls={'gain': .7})
        self.m.copy_gp8_sound(path, amp, copied, 'Alternate')
        changes = [rse_engine.Switch(bar=0,position=pos,sound_index=i)
                   for i,pos in enumerate((0,.5))]
        self.m.set_gp8_sound_automation(copied, out, changes)
        result = self.m.get_gp8_effect_chain(out, sound_index=1)['data']
        self.assertEqual(result['effects'][0]['controls']['gain'], .7)
        self.assertEqual([x['position'] for x in result['automation']], [0,.5])

    def test_partial_capo(self):
        import practice
        practice.register_practice(self.m, None)
        initial = self.create()
        partial = str(self.root/'partial.gp')
        self.m.set_capo(2,source=initial,output_path=partial,strings=[2])
        track = gp8.Score(partial).ts[0]
        self.assertEqual(gp8.partial_capo(track), dict(fret=2, strings=[2]))
        cleared = str(self.root/'clear.gp')
        self.m.set_capo(0,source=partial,output_path=cleared,strings=[])
        self.assertEqual(gp8.capo(gp8.Score(cleared).ts[0]),0)

    def test_tuplet_merge(self):
        import score_ops
        from positions import rhythm
        s = gp8.Score(self.create())
        beats = [gp8.Beat8(duration=4,tuplet=gp8.Tuplet8(num=3,den=2),
                           notes=[gp8.Note8(string=1,fret=4)])]*6
        s.replace(0,0,0,beats)
        s.replace(0,0,1,[gp8.Beat8(duration=1,notes=[gp8.Note8(string=3,fret=6)])])
        score_ops.merge(s,0,0)
        s.validate_ties(0,0)
        v = s.ref(s.bar(0,0),'Voices','Voice',0)
        self.assertEqual(sum(rhythm(s,s.table['Beat'][i]) for i in gp8.value(v,'Beats').split()),3840)

    def test_restart(self):
        a,b,c,d = [self.root/(x+'.gp') for x in 'abcd']
        a.write_bytes(b'old')
        b.write_bytes(b'new')
        self.assertTrue(history.remember(a,b))
        subprocess.run([sys.executable, '-c',
                        'import history,sys; history.restore(sys.argv[1],sys.argv[2],"undo")',
                        str(b),str(c)],cwd=SRC, check=True)
        self.assertEqual(c.read_bytes(), b'old')
        history.restore(c,d,'redo')
        self.assertEqual(d.read_bytes(), b'new')

    def test_backing_repeat(self):
        s = gp8.Score(self.create())
        gp8.add(s.bars[0], 'Repeat', start='true')
        gp8.add(s.bars[1], 'Repeat', end='true', count='2')
        repeat = str(self.root/'repeat.gp')
        s.save(repeat)
        wav = self.root/'pulse.wav'
        media.write_wave(wav, (5000*np.sin(np.arange(9*22050)*.12)).astype('<i2'))
        out = str(self.root/'mix.gp')
        result = media.attach(gp8.Score(repeat),str(wav),out,None,120,0)
        self.assertEqual(result['bar_seconds'], [0,2,4,6])
        with ZipFile(out) as archive:
            data = archive.read('Content/score.gpif')
            self.assertIn(b'<Title><![CDATA[Check & test]]>', data)
            self.assertIn(b'<EmbeddedFilePath><![CDATA[Content/Assets/backing-track.wav]]>',data)
            self.assertEqual(data.count(b'<BarOccurrence>1</BarOccurrence>'),2)
        self.assertFalse(np.array_equal(media.render(out), media.render(out, .5)))

    def test_tempo_exchange(self):
        path = self.root/'meter.mid'
        midi = mido.MidiFile(ticks_per_beat=480)
        t = midi.add_track()
        t.append(mido.MetaMessage('time_signature', numerator=3,denominator=4))
        t.append(mido.Message('note_on',note=57))
        t.append(mido.MetaMessage('set_tempo',tempo=600000,time=480))
        t.append(mido.MetaMessage('time_signature',numerator=4,denominator=4,time=960))
        t.append(mido.Message('note_off',note=57,time=480))
        midi.save(path)
        song = formats.midi_part(path,0,[64,59,55,50,45,40])
        first = song.tracks[0].measures[0].voices[0].beats[0].notes[0].effect
        first.vibrato = first.palmMute = True
        xml = self.root/'exchange.musicxml'
        interchange.export_part(interchange.Part(SimpleNamespace(current_song=song),0),xml)
        result = interchange.read_part(xml,0)
        self.assertEqual([h.timeSignature.numerator for h in result.measureHeaders],[3,4])
        beats = result.tracks[0].measures[0].voices[0].beats
        self.assertEqual(beats[4].effect.mixTableChange.tempo.value,100)
        self.assertTrue(beats[0].notes[0].effect.vibrato and beats[0].notes[0].effect.palmMute)

    def test_harmony(self):
        t = np.arange(22050*5)/22050
        signal = np.exp(-10*(t%.5))
        mono = audio_analysis.analyze(signal*np.sin(2*np.pi*440*t),key_estimate)
        self.assertIsNone(mono['key'])
        chord = signal*sum(np.sin(2*np.pi*f*t) for f in (261.63,329.63,392,493.88))
        self.assertEqual(audio_analysis.analyze(chord,key_estimate)['chords'][0]['chord'],'Cmaj7')

class InstrumentTest(unittest.TestCase):
    def test_profile_pitches_in_alphatab(self):
        import io
        registry = Registry()
        gp8.register_gp8(registry)
        with tempfile.TemporaryDirectory() as folder, patch.object(gp8,'TEMPLATE',Path(folder)/'missing'), patch.dict(os.environ,GP_MCP_HOME=folder):
            os.environ.pop('GP8_TEMPLATE',None)
            for instrument, (_,_,pitches) in gp8.INSTRUMENTS.items():
                with self.subTest(instrument=instrument):
                    path = str(Path(folder)/(instrument+'.gp'))
                    note = gp8.Note8(string=len(pitches),fret=0)
                    registry.create_gp8_score(path, [[gp8.Beat8(duration=1, notes=[note])]],
                                              instrument=instrument, tempo=120,numerator=4)
                    score = gp8.Score(path)
                    self.assertEqual(score.describe(0,0,1)['tuning'],pitches)
                    raw = subprocess.check_output(['node', str(SRC/'gp_backend/midi.mjs'),path])
                    midi = mido.MidiFile(file=io.BytesIO(raw))
                    self.assertEqual([n.note for n in midi if n.type=='note_on' and n.velocity], [pitches[-1]])
