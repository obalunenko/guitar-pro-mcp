"""Local GP8 backing track alignment and score previews."""
from pathlib import Path
from fractions import Fraction
import tempfile
import subprocess
import wave
from zipfile import ZipFile

import numpy as np
import mido
from audio_analysis import analyze, decode, ffmpeg, RATE
from harmony import key_estimate
from gp8 import Score, add, one, value, children
from score_ops import group
from positions import Part
from project_io import staged, audio_features, write_project


def attach(s,path,out,marks,bpm,offset):
    if audio_features(s.path,s.doc) or Path(out).suffix.lower()!='.gp':
        raise ValueError('Choose a project without backing audio and a fresh .gp destination')
    if not 35<=bpm<=260 or not offset>=0:
        raise ValueError('Invalid BPM or offset')
    duration=len(decode(path))/RATE
    if marks is None:
        marks=[]
        time=offset
        for h in s.bars:
            marks.append(time)
            time+=240*float(Fraction(value(h,'Time')))/bpm
    if len(marks)!=len(s.bars) or not all(0<=x<duration for x in marks) or any(
            a>=b for a,b in zip(marks,marks[1:])):
        raise ValueError('Supply one increasing start time in seconds per measure within audio duration')
    name='Content/Assets/backing-track'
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
                ('Filter',6),('FramesPerPixel',400),('FramePadding',-round(marks[0]*44100)),
                ('Semitones',0),('Cents',0)]:
        add(backing,k,v)
    params=['0.5']*16
    params[9],params[12]='0','0.8'
    add(add(backing,'ChannelStrip'),'Parameters',' '.join(params))
    autos=group(one(s.root,'MasterTrack'),'Automations')
    original=next((value(a,'Value').split()[0] for a in children(autos,'Automation')
                   if value(a,'Type')=='Tempo'),bpm)
    for i,t in enumerate(marks):
        a=add(autos,'Automation')
        for k,v in [('Type','SyncPoint'),('Linear','false'),('Bar',i),('Position',0),('Visible','true')]:
            add(a,k,v)
        data=add(a,'Value')
        speed=240*float(Fraction(value(s.bars[i],'Time')))/(marks[i+1]-t) if i+1<len(marks) else bpm
        for k,v in [('BarIndex',i),('BarOccurrence',0),('ModifiedTempo',speed),('OriginalTempo',original),
                    ('FrameOffset',round((t-marks[0])*44100))]:
            add(data,k,v)
    def verify(temp):
        Score(temp)
        with ZipFile(temp) as archive:
            if archive.read(name)!=Path(path).read_bytes():
                raise ValueError('Backing track verification failed')
    write_project(s.path,out,s.doc,verify,assets={name:Path(path)})
    return dict(status='success',path=out,bar_seconds=marks)


def render(path):
    backend=Path(__file__).with_name('gp_backend')/'midi.mjs'
    with tempfile.TemporaryFile() as f:
        subprocess.run(['node',str(backend),str(Path(path).resolve())],stdout=f,check=True,timeout=60)
        f.seek(0)
        midi=mido.MidiFile(file=f)
    t=0.
    playing={}
    spans=[]
    for msg in midi:
        t+=msg.time
        if t>1200:
            raise ValueError('Maximum 20 minutes')
        if msg.type not in ('note_on','note_off'):
            continue
        key=(msg.channel,msg.note)
        if key in playing:
            start,vel=playing.pop(key)
            spans.append((start,t,msg.note,vel))
        if msg.type=='note_on' and msg.velocity:
            playing[key]=(t,msg.velocity)
    if not spans:
        raise ValueError('No playable MIDI events')
    mix=np.zeros(int((t+.3)*RATE),dtype='f')
    for start,stop,n,v in spans:
        idx=round(start*RATE)
        dur=min(15,stop-start)
        x=np.arange(int((dur+.15)*RATE))/RATE
        phase=x*2*np.pi*440*2**((n-69)/12)
        env=np.minimum(1,x*300)*np.exp(-1.4*x-35*np.maximum(0,x-dur))
        mix[idx:idx+len(x)]+=(np.sin(phase)+.32*np.sin(2*phase)+.12*np.sin(3*phase))*env*v
    return (mix*(28500/max(1e-8,float(abs(mix).max())))).astype('<i2')


def write_wave(path,data):
    with wave.open(str(path),'wb') as w:
        w.setparams((1,2,RATE,0,'NONE','NONE'))
        w.writeframes(data.tobytes())


def pdf(p,path):
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from interchange import signature
    with PdfPages(path) as doc:
        per_page=max(2,48//(len(p.open)+2))
        for first in range(0,p.count,per_page):
            fig=Figure(figsize=(8.27,11.69))
            fig.text(.08,.95,'Guitar TAB   /   '+str(first+1)+'–'+str(min(first+per_page,p.count)),size=15)
            for i in range(first,min(first+per_page,p.count)):
                num,den=signature(p,i)
                top=.88-(i-first)*.84/per_page
                fig.text(.045,top,str(i+1),size=8)
                fig.text(.083,top+.021,f'{num}/{den}',size=8)
                for j,n in enumerate(p.open):
                    y=top-.015*j
                    fig.text(.08,y,str(n),size=7)
                    fig.add_artist(__import__('matplotlib.lines',fromlist=['Line2D']).Line2D(
                        [.12,.95],[y+.003]*2,transform=fig.transFigure,color='.6',linewidth=.45))
                for b in p.frames:
                    if b.measure==i:
                        for n in b.notes:
                            x=.13+.8*float(b.start)/(3840*num/den)
                            fig.text(x,top-.015*(n.string-1),str(n.fret),size=9,
                                     bbox=dict(facecolor='white',edgecolor='none',pad=.2))
            doc.savefig(fig)


def register_media(mcp,c):
    @mcp.tool()
    def analyze_audio(file_path:str,bpm:float|None=None,first_beat:float|None=None,
                      beats_per_bar:int=4)->dict:
        """Estimate local MP3/WAV pulse, key, major/minor changes and recurring four-bar patterns. Check downbeat manually."""
        return analyze(decode(file_path),key_estimate,bpm,first_beat,beats_per_bar)

    @mcp.tool()
    def add_gp8_backing(file_path:str,audio_path:str,output_path:str,bpm:float,
                        offset_seconds:float=0,bar_seconds:list[float]|None=None)->dict:
        """Embed local MP3/WAV with one sync point per written bar. Supply the first downbeat or explicit bar times."""
        return attach(Score(file_path),audio_path,output_path,bar_seconds,bpm,offset_seconds)

    @mcp.tool()
    def export_preview(output_path:str,source:str|None=None,track_index:int=0)->dict:
        """PDF timed TAB for one track, or synthesized WAV/MP3 of the score. Audio omits RSE and embedded backing."""
        import guitarpro
        ext=Path(output_path).suffix.lower()
        with staged(output_path) as tmp, tempfile.TemporaryDirectory() as folder:
            if ext=='.pdf':
                pdf(Part(c,track_index,source),tmp)
            elif ext in ('.wav','.mp3'):
                if not source:
                    source=str(Path(folder)/'legacy.gp5')
                    guitarpro.write(c.current_song,source)
                samples=render(source)
                wav=tmp if ext=='.wav' else Path(folder)/'preview.wav'
                write_wave(wav,samples)
                if ext=='.mp3':
                    subprocess.run([ffmpeg(),'-nostdin','-v','error','-i',str(wav),'-codec:a',
                                    'libmp3lame','-b:a','160k',str(tmp)],check=True,timeout=120)
            else:
                raise ValueError('Use .pdf, .wav or .mp3')
        return dict(status='success',path=output_path)
