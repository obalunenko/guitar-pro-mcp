"""Local GP8 backing track alignment and score previews."""
from pathlib import Path
from typing import Literal
from rse import set_text, text
from fractions import Fraction
import json
import tempfile
import subprocess
import wave
from zipfile import ZipFile

import numpy as np
from audio_analysis import analyze, decode, ffmpeg, RATE
from harmony import key_estimate
from gp8 import Score, add, one, value, children
from score_ops import group
from project_io import staged, audio_features, write_project


def attach(s,path,out,marks,bpm,offset):
    if audio_features(s.path,s.doc) or Path(out).suffix.lower()!='.gp':
        raise ValueError('Choose a project without backing audio and a fresh .gp destination')
    name='Content/Assets/backing-track'+Path(path).suffix.lower()
    assets=group(s.root,'Assets')
    used={a.getAttribute('id') for a in children(assets,'Asset')}
    key=next(str(i) for i in range(len(used)+1) if str(i) not in used)
    asset=add(assets,'Asset',id=key)
    add(asset,'OriginalFilePath',Path(path).name)
    add(asset,'EmbeddedFilePath',name)
    backing=add(s.root,'BackingTrack')
    s.root.insertBefore(backing,assets)
    for k,v in [('IconId',21),('Color','0 0 0'),('Name','Backing'),('ShortName','Audio'),
                ('PlaybackState','Default'),('Enabled','true'),('Source','Local'),('AssetId',key),
                ('Filter',6),('FramesPerPixel',400),('FramePadding',0),
                ('Semitones',0),('Cents',0)]:
        add(backing,k,v)
    params=['0.5']*16
    params[9],params[12]='0','0.8'
    add(add(backing,'ChannelStrip'),'Parameters',' '.join(params))
    marks = synchronize(s,backing,path,marks,bpm,offset)
    def verify(temp):
        Score(temp)
        with ZipFile(temp) as archive:
            if archive.read(name)!=Path(path).read_bytes():
                raise ValueError('Backing track verification failed')
    write_project(s.path,out,s.doc,verify,assets={name:Path(path)})
    return dict(status='success',path=out,bar_seconds=marks)


def synchronize(s,backing,path,marks,bpm,offset):
    if not 35<=bpm<=260 or not offset>=0:
        raise ValueError('Invalid BPM or offset')
    duration=len(decode(path))/RATE
    order = list(range(len(s.bars)))
    if any(children(h, tag) for h in s.bars for tag in ('Repeat','AlternateEndings','Directions')):
        order = json.loads(backend_output(s.path, 'order'))
        if not order or len(order) > 20000:
            raise ValueError('Unsupported playback order')
    if marks is None:
        marks=[]
        time=offset
        for index in order:
            h = s.bars[index]
            marks.append(time)
            time+=240*float(Fraction(value(h,'Time')))/bpm
    if len(marks)!=len(order) or not all(0<=x<duration for x in marks) or any(
            a>=b for a,b in zip(marks,marks[1:])):
        raise ValueError('Supply one increasing start time in seconds per played measure including repeats within audio duration')
    set_text(one(backing, 'FramePadding'),str(-round(marks[0]*44100)))
    autos=group(one(s.root,'MasterTrack'),'Automations')
    for event in children(autos,'Automation'):
        if value(event,'Type')=='SyncPoint':
            autos.removeChild(event)
    original=next((value(a,'Value').split()[0] for a in children(autos,'Automation')
                   if value(a,'Type')=='Tempo'),bpm)
    occurrences = {}
    for j,t in enumerate(marks):
        i = order[j]
        occurrence = occurrences.get(i, 0)
        occurrences[i] = occurrence + 1
        a=add(autos,'Automation')
        for k,v in [('Type','SyncPoint'),('Linear','false'),('Bar',i),('Position',0),('Visible','true')]:
            add(a,k,v)
        data=add(a,'Value')
        speed=240*float(Fraction(value(s.bars[i],'Time')))/(marks[j+1]-t) if j+1<len(marks) else bpm
        for k,v in [('BarIndex',i),('BarOccurrence',occurrence),('ModifiedTempo',speed),('OriginalTempo',original),
                    ('FrameOffset',round((t-marks[0])*44100))]:
            add(data,k,v)
    return marks


def edit_backing(s, action, out, path, marks, bpm, offset):
    backing = one(s.root, 'BackingTrack')
    key = value(backing, 'AssetId')
    assets = one(s.root, 'Assets')
    matches = [a for a in children(assets,'Asset') if a.getAttribute('id') == key]
    if len(matches) != 1:
        raise ValueError('Expected one backing asset')
    asset = matches[0]
    name = value(asset,'EmbeddedFilePath')
    ext = Path(value(asset,'OriginalFilePath')).suffix.lower()
    if not name.startswith('Content/Assets/') or ext not in ('.mp3','.wav'):
        raise ValueError('Use embedded WAV or MP3')
    autos = one(one(s.root,'MasterTrack'),'Automations')
    points = [a for a in children(autos,'Automation') if value(a,'Type')=='SyncPoint']
    with ZipFile(s.path) as archive:
        audio = archive.read(name)
    if action == 'inspect':
        padding = int(value(backing,'FramePadding','0'))
        return dict(status='success', name=value(asset,'OriginalFilePath'), bytes=len(audio),
                    bar_seconds=[(int(value(one(a,'Value'),'FrameOffset'))-padding)/44100 for a in points])
    if not out or Path(out).suffix.lower() != '.gp':
        raise ValueError('Supply a new .gp output')
    if action == 'resync':
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/('original'+ext)
            source.write_bytes(audio)
            times = synchronize(s,backing,source,marks,bpm,offset)
        return dict(s.save(out), bar_seconds=times)
    if (sum(text(n)==key for n in s.root.getElementsByTagName('AssetId')) != 1
            or sum(text(n)==name for n in s.root.getElementsByTagName('EmbeddedFilePath')) != 1):
        raise ValueError('Backing asset is shared')
    replacements = {}
    times = []
    if action == 'detach':
        for event in points:
            autos.removeChild(event)
        assets.removeChild(asset)
        s.root.removeChild(backing)
    elif action == 'replace' and path:
        source = Path(path).resolve()
        times = synchronize(s,backing,source,marks,bpm,offset)
        new_name = 'Content/Assets/backing-track'+source.suffix.lower()
        set_text(one(asset,'EmbeddedFilePath'),new_name)
        set_text(one(asset,'OriginalFilePath'),source.name)
        for stale in children(asset,'OriginalFileSha1'):
            asset.removeChild(stale)
        replacements[new_name] = source
    else:
        raise ValueError('Supply replacement audio')
    def verify(result):
        Score(result)
        with ZipFile(result) as archive:
            if any(archive.read(k) != v.read_bytes() for k,v in replacements.items()):
                raise ValueError('Backing verification failed')
    write_project(s.path,out,s.doc,verify,assets=replacements,remove_assets=(name,))
    return dict(status='success',path=out,bar_seconds=times)


def backend_output(path, mode):
    backend = Path(__file__).with_name('gp_backend') / 'midi.mjs'
    return subprocess.check_output(['node', str(backend), str(Path(path).resolve()), mode],
                                   timeout=90)


def render(path, backing_volume=0):
    raw = backend_output(path, 'audio')
    stereo = np.frombuffer(raw, dtype='<f4').reshape(-1, 2)
    if not len(stereo) or not np.isfinite(stereo).all() or not stereo.any():
        raise ValueError('No playable MIDI events')
    mix = stereo.mean(axis=1)
    if not 0 <= backing_volume <= 2:
        raise ValueError('Use backing_volume from 0 to 2')
    if backing_volume:
        score = Score(path)
        backing = one(score.root, 'BackingTrack')
        key = value(backing, 'AssetId')
        asset, = [a for a in children(one(score.root, 'Assets'), 'Asset') if a.getAttribute('id') == key]
        name = value(asset, 'EmbeddedFilePath')
        suffix = Path(value(asset, 'OriginalFilePath')).suffix.lower()
        if suffix not in ('.wav', '.mp3') or not name.startswith('Content/Assets/'):
            raise ValueError('Expected embedded WAV or MP3')
        with tempfile.TemporaryDirectory() as folder, ZipFile(path) as archive:
            audio = Path(folder) / ('backing' + suffix)
            audio.write_bytes(archive.read(name))
            samples = decode(audio)
        offset = round(int(value(backing, 'FramePadding', '0')) * RATE / 44100)
        start = max(0, offset)
        samples = samples[max(0, -offset):]
        size = min(len(samples), len(mix) - start)
        if size <= 0:
            raise ValueError('Backing outside playback range')
        mix[start:start+size] += samples[:size] * backing_volume
    return (mix * (28500 / max(1e-8, float(abs(mix).max())))).astype('<i2')


def write_wave(path,data):
    with wave.open(str(path),'wb') as w:
        w.setparams((1,2,RATE,0,'NONE','NONE'))
        w.writeframes(data.tobytes())


def register_media(mcp,c):
    @mcp.tool()
    def analyze_audio(file_path:str,bpm:float|None=None,first_beat:float|None=None,
                      beats_per_bar:int=4,pattern_bars:int=4)->dict:
        """Estimate local MP3/WAV pulse, key, triads and seventh chords and repeating 1..16 bar patterns. Section roles are heuristic hints."""
        return analyze(decode(file_path),key_estimate,bpm,first_beat,beats_per_bar,pattern_bars)

    @mcp.tool()
    def add_gp8_backing(file_path:str,audio_path:str,output_path:str,bpm:float,
                        offset_seconds:float=0,bar_seconds:list[float]|None=None)->dict:
        """Embed local MP3/WAV with one sync point per played bar including repeats. Supply the first downbeat or explicit bar times."""
        return attach(Score(file_path),audio_path,output_path,bar_seconds,bpm,offset_seconds)

    @mcp.tool()
    def edit_gp8_backing(file_path:str, action:Literal['inspect','resync','replace','detach'],
                         output_path:str|None=None, audio_path:str|None=None, bpm:float=120,
                         offset_seconds:float=0, bar_seconds:list[float]|None=None)->dict:
        """Inspect or edit a single embedded track. Resync keeps the audio intact. Replace needs audio_path. Writes require a new .gp."""
        return edit_backing(Score(file_path),action,output_path,audio_path,bar_seconds,bpm,offset_seconds)

    @mcp.tool()
    def export_preview(output_path:str,source:str|None=None,track_index:int=0,backing_volume:float=0)->dict:
        """PDF staff and TAB for one track, or synthesized WAV/MP3 of the score. SoundFont playback with bends. Optional embedded backing gain 0..2. No proprietary RSE."""
        import guitarpro
        ext=Path(output_path).suffix.lower()
        with staged(output_path) as tmp, tempfile.TemporaryDirectory() as folder:
            if not source:
                source=str(Path(folder)/'legacy.gp5')
                guitarpro.write(c.current_song,source)
            if ext=='.pdf':
                from notation import pdf
                pdf(source,track_index,tmp)
            elif ext in ('.wav','.mp3'):
                samples=render(source,backing_volume)
                wav=tmp if ext=='.wav' else Path(folder)/'preview.wav'
                write_wave(wav,samples)
                if ext=='.mp3':
                    subprocess.run([ffmpeg(),'-nostdin','-v','error','-i',str(wav),'-codec:a',
                                    'libmp3lame','-b:a','160k',str(tmp)],check=True,timeout=120)
            else:
                raise ValueError('Use .pdf, .wav or .mp3')
        return dict(status='success',path=output_path)
