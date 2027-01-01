"""Local signal analysis, independent of Guitar Pro or MCP."""
import math
from pathlib import Path
import shutil
import subprocess
import wave

import numpy as np

RATE=22050
NAMES='C C# D D# E F F# G G# A A# B'.split()


def ffmpeg():
    binary=shutil.which('ffmpeg')
    if binary:
        return binary
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:
        raise RuntimeError('Install imageio-ffmpeg or FFmpeg for compressed audio') from exc


def decode(path):
    path=Path(path).resolve()
    if path.suffix.lower() not in ('.mp3','.wav') or path.stat().st_size>120*1024**2:
        raise ValueError('Use a local MP3 or WAV up to 120 MiB')
    if path.suffix.lower()=='.wav':
        with wave.open(str(path),'rb') as w:
            rate=w.getframerate()
            if w.getnframes()>rate*1200:
                raise ValueError('Audio exceeds 20 minutes')
            if w.getsampwidth()==2 and w.getnchannels()<=2:
                data=np.frombuffer(w.readframes(w.getnframes()),dtype='<i2')
                x=data.reshape(-1,w.getnchannels()).mean(axis=1,dtype=np.float32)/32768
                if rate==RATE:
                    return x
                return np.interp(np.arange(0,len(x),rate/RATE),np.arange(len(x)),x).astype('f')
    data=subprocess.check_output([ffmpeg(),'-v','error','-nostdin','-protocol_whitelist','file,pipe',
        '-f',path.suffix[1:].lower(),'-i',str(path),'-t','1201','-ar',str(RATE),'-ac','1',
        '-f','f32le','pipe:1'],timeout=90)
    if len(data)>1200*RATE*4:
        raise ValueError('Audio exceeds 20 minutes')
    return np.frombuffer(data,dtype='<f4')


def beat_grid(x):
    hop=220
    env=np.sqrt(np.mean(x[:len(x)//hop*hop].reshape(-1,hop)**2,axis=1))
    onset=np.maximum(0,np.diff(env,prepend=0))
    if not onset.any():
        raise ValueError('Silent input')
    length=2**math.ceil(math.log2(2*len(onset)))
    ac=np.fft.irfft(abs(np.fft.rfft(onset,length))**2,length)
    lo,hi=round(60*RATE/hop/200),round(60*RATE/hop/55)
    # Fractional periods spread correlation over adjacent frames. Compare
    # their total energy so an integer-aligned second harmonic cannot win
    # just because its peak landed exactly on a sample.
    support = np.convolve(ac, [0.75, 1, 1, 1, 0.75], mode='same')
    lag = max(range(lo, hi+1), key=lambda k: support[k] + .35*support[2*k])
    lag = lag - 1 + int(np.argmax(ac[lag-1:lag+2]))
    peaks=[]
    for n in range(1,min(10,len(onset)//lag)):
        start=n*lag-3
        peak=start+int(np.argmax(ac[start:start+7]))
        if ac[peak]>.15*ac[0]:
            area = np.maximum(0, ac[peak-2:peak+3])
            peaks.append((peak + np.average(np.arange(-2,3), weights=area))/n)
    period=float(np.median(peaks)) if peaks else lag
    # Phase wraps at the beat boundary. Pool adjacent bins across zero,
    # then anchor the grid to an actual attack, including after a quiet intro.
    bins = round(period)
    positions = np.rint(np.arange(len(onset)) * bins / period).astype(int) % bins
    weights = np.bincount(positions, weights=onset, minlength=bins)
    center = (np.roll(weights, 1) + 2 * weights + np.roll(weights, -1)).argmax()
    distance = np.abs(positions - center)
    aligned = np.minimum(distance, bins - distance) <= 2
    attacks = np.where(aligned, onset, 0)
    phase = int(np.argmax(attacks >= .2 * attacks.max()))
    return 60*RATE/hop/period,float(phase)*hop/RATE,float(ac[lag]/max(ac[0],1e-12))


def chroma(signal):
    spectrum=np.abs(np.fft.rfft(signal*np.hanning(len(signal)),n=16384))
    freq=np.fft.rfftfreq(16384,1/RATE)
    peaks=np.where((spectrum[1:-1]>spectrum[:-2])&(spectrum[1:-1]>=spectrum[2:]))[0]+1
    peaks=peaks[(freq[peaks]>55)&(freq[peaks]<1800)]
    notes=np.rint(69+12*np.log2(freq[peaks]/440)).astype(int)%12
    bins=np.bincount(notes,weights=spectrum[peaks],minlength=12)
    return bins/max(1e-9,np.linalg.norm(bins))


def section_hints(sections, x):
    """Suggest roles only where distinct repeated groups and energy contrast support them."""
    from collections import Counter
    counts = Counter(s['pattern'] for s in sections)
    energy = {}
    for i,section in enumerate(sections):
        stop = sections[i+1]['seconds'] if i+1<len(sections) else len(x)/RATE
        segment = x[round(section['seconds']*RATE):round(stop*RATE)]
        rms = float(np.sqrt(np.mean(segment**2))) if len(segment) else 0
        section.update(end_seconds=round(stop,3),rms=round(rms,5),
                       occurrences=counts[section['pattern']],role_hint=None)
        energy.setdefault(section['pattern'],[]).append(rms)
    repeated = {k:float(np.median(v)) for k,v in energy.items() if len(v)>1 and np.median(v)>1e-5}
    if len(repeated)<2:
        return
    loud = max(repeated,key=repeated.get)
    if repeated[loud] < 1.25*min(repeated.values()):
        return
    for i,section in enumerate(sections):
        key = section['pattern']
        if key==loud:
            section['role_hint']='chorus'
        elif key in repeated and repeated[key]*1.25 <= repeated[loud]:
            section['role_hint']='verse'
        elif counts[key]==1 and section['rms']>1e-5:
            section['role_hint']='intro' if i==0 else 'outro' if i==len(sections)-1 else 'bridge'


def analyze(x,key_estimator,bpm=None,first_beat=None,beats_per_bar=4,pattern_bars=4):
    if len(x)<RATE*3 or not np.isfinite(x).all():
        raise ValueError('Provide at least three seconds of finite audio')
    estimate,phase,confidence=beat_grid(x)
    tempo=estimate if bpm is None else bpm
    start=phase if first_beat is None else first_beat
    if not 35<=tempo<=260 or not 0<=start<len(x)/RATE or not 1<=beats_per_bar<=16:
        raise ValueError('Invalid beat grid')
    length=60/tempo
    times=np.arange(start,len(x)/RATE,length)
    # Tempo estimation can leave a sub-frame tail at an exact bar boundary.
    if len(times) > 1 and len(x) - round(times[-1] * RATE) < 1024:
        times = times[:-1]
    features=[]
    for t in times:
        segment=x[round(t*RATE):round((t+length)*RATE)]
        # Normalized chroma from a near-silent MP3 tail can otherwise
        # contribute as much evidence as the attack of a note.
        parts = [segment[i:i+8192] for i in range(0,len(segment)-1023,8192)]
        energy = np.array([np.linalg.norm(part) for part in parts])
        features.append(np.average([chroma(part) for part in parts], axis=0, weights=energy)
                        if energy.any() else np.zeros(12))
    features=np.asarray(features)
    library=[]
    for i,name in enumerate(NAMES):
        for intervals,suffix in [((4,7),''), ((3,7),'m'), ((4,7,10),'7'), ((4,7,11),'maj7'),
                                 ((3,7,10),'m7'), ((2,7),'sus2'), ((5,7),'sus4'), ((3,6),'dim')]:
            vec=np.zeros(12)
            vec[[i]+[(i+k)%12 for k in intervals]]=1/math.sqrt(1+len(intervals))
            library.append((name+suffix,vec))
    chords=[]
    for t,f in zip(times,features):
        strength,label=max((float(f@v),name) for name,v in library)
        if strength<.68 or np.count_nonzero(f > .12*f.max()) < 3:
            label=None
        if not chords or chords[-1]['chord']!=label:
            chords.append(dict(seconds=round(float(t),3),chord=label,similarity=round(strength,3)))
    # Group repeated windows by their ordered harmonic profiles.
    sections=[]
    patterns=[]
    if not 1 <= pattern_bars <= 16:
        raise ValueError("Use 1..16 bars per pattern")
    size=pattern_bars*beats_per_bar
    for i in range(0,len(features),size):
        part=features[i:i+size].flatten()
        v=np.pad(part,(0,size*12-len(part)))
        v/=max(np.linalg.norm(v),1e-9)
        idx=next((j for j,p in enumerate(patterns) if float(v@p)>.82),len(patterns))
        if idx==len(patterns):
            patterns.append(v)
        if not sections or sections[-1]['pattern']!=idx+1:
            sections.append(dict(seconds=round(float(times[i]),3),pattern=idx+1))
    section_hints(sections,x)
    hist = features.sum(axis=0)
    hist[hist < .15 * hist.max()] = 0
    return dict(status='success',bpm=round(tempo,2),estimated_bpm=round(estimate,2),
                pattern_bars=pattern_bars,pulse_strength=round(confidence,3),first_beat=round(start,3),
                key=key_estimator(hist.tolist()),chords=chords,sections=sections,
                bar_seconds=[round(float(t),4) for t in times[::beats_per_bar]])
