"""Symbolic harmony and fretted exercises. No audio input."""
import re
from statistics import correlation
from typing import Literal
import guitarpro.models as g
from editor import apply_event, Event
from interchange import NAMES, signature
from positions import Part
from fretboard import Hit, candidates

TUNINGS={'standard':[64,59,55,50,45,40],'drop_d':[64,59,55,50,45,38],
         'eb':[63,58,54,49,44,39],'seven':[64,59,55,50,45,40,35],
         'bass':[43,38,33,28]}
INTERVALS={'':(0,4,7),'m':(0,3,7),'5':(0,7),'dim':(0,3,6),'aug':(0,4,8),
           'sus2':(0,2,7),'sus4':(0,5,7),'7':(0,4,7,10),'maj7':(0,4,7,11),'m7':(0,3,7,10)}
# Krumhansl-Kessler pitch-class weights, indexed from tonic.
PROFILES={'major':[6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88],
          'minor':[6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17]}


def symbol(pitches):
    pcs={x%12 for x in pitches}
    for root in sorted(set(pitches)):
        for suffix,intervals in INTERVALS.items():
            if pcs=={(root+i)%12 for i in intervals}:
                return NAMES[root%12]+suffix
    return None


def key_estimate(hist):
    if len(set(hist))<2 or sum(x>0 for x in hist)<3:
        return None
    score,name=max((correlation(hist,profile[-i:]+profile[:-i]),NAMES[i]+' '+mode)
        for mode,profile in PROFILES.items() for i in range(12))
    return dict(name=name,correlation=round(score,4))


def analyze(p,engine):
    hist=[0.]*12
    bars=[[] for _ in range(p.count)]
    pitches=[]
    if engine=='music21':
        try:
            from music21 import stream, chord, harmony
        except ImportError as ex:
            raise ValueError('Install requirements-analysis.txt for music21') from ex
        score=stream.Stream()
    offset=0
    for b in p.frames:
        bars[b.measure].append(b)
        for n in b.notes:
            hist[n.midi%12]+=float(b.length)
            pitches.append(n.midi)
    if not pitches:
        raise ValueError('No pitched notes')
    result=[]
    for i,frames in enumerate(bars):
        num,den=signature(p,i)
        unit=3840/den
        if engine=='music21':
            for b in frames:
                if b.notes and b.length:
                    ch=chord.Chord([n.midi for n in b.notes])
                    ch.duration.quarterLength=float(b.length)/960
                    score.insert((offset+float(b.start))/960,ch)
        def label(ns):
            if engine=='music21' and len(set(ns))>=2:
                return harmony.chordSymbolFigureFromChord(chord.Chord(ns))
            return symbol(ns)
        # Analyze only pitches that sound together, even within a meter beat.
        changes=[]
        boundaries=sorted({point for frame in frames if frame.length
                           for point in (frame.start,frame.start+frame.length)})
        for tick in boundaries:
            active=[n.midi for frame in frames if frame.start<=tick<frame.start+frame.length
                    for n in frame.notes]
            if active:
                changes.append((tick,label(active)))

        def common(labels):
            unique=set(labels)
            return next(iter(unique)) if len(unique)==1 else None

        beats=[]
        for j in range(num):
            start=j*unit
            held=[n.midi for frame in frames if frame.start<start<frame.start+frame.length
                  for n in frame.notes]
            labels=[name for tick,name in changes if start<=tick<start+unit]
            if held and start not in boundaries:
                labels.append(label(held))
            beats.append(common(labels))
        result.append(dict(measure=i,chord=common(name for _,name in changes),beats=beats,
                           changes=[dict(tick=float(tick),chord=name) for tick,name in changes]))
        offset+=unit*num
    key=key_estimate(hist)
    if engine=='music21' and key:
        k=score.analyze('key')
        key=dict(name=str(k),correlation=k.correlationCoefficient)
    return dict(status='success',engine=engine,key=key,low=min(pitches),high=max(pitches),bars=result)


def parse_tab(data,strings):
    """Aligned digit starts are simultaneous. Compact form uses s:f+s:f and - for rest."""
    lines=[x.strip() for x in data.splitlines() if x.strip()]
    if len(lines)==1 and ':' in data:
        result=[]
        for token in data.replace('|',' ').split():
            if token=='-':
                result.append([])
                continue
            if not re.fullmatch(r'\d+:\d+(?:\+\d+:\d+)*',token):
                raise ValueError('Use string:fret, + for chords or - for rests')
            result.append([tuple(map(int,y.split(':'))) for y in token.split('+')])
        return result
    if len(lines)!=strings:
        raise ValueError('Expected one TAB row per string, highest first')
    columns={}
    for st,row in enumerate(lines,1):
        if not re.fullmatch(r'[A-Ga-g]?[#b]?\|[-0-9 |]+',row):
            raise ValueError('Use numeric TAB with explicit | delimiters')
        for match in re.finditer(r'\d+',row.split('|',1)[1]):
            columns.setdefault(match.start(),[]).append((st,int(match.group())))
    return [columns[i] for i in sorted(columns)]


def voicing(name,tuning):
    match=re.fullmatch(r'([A-G])([b#]?)(.*)',name)
    if not match or match[3] not in INTERVALS:
        raise ValueError(f'Unknown chord {name}')
    pc=NAMES.index(match[1])+{'b':-1,'#':1,'':0}[match[2]]
    root=min(tuning)+(pc-min(tuning))%12
    from itertools import product
    intervals=INTERVALS[match[3]]
    shapes=[]
    for octaves in product((0,12),repeat=len(intervals)-1):
        ns=[Hit(0,0,root+i+extra) for i,extra in zip(intervals,(0,*octaves))]
        shapes.extend(candidates(ns,tuning,24,'lowest_fret'))
    if not shapes:
        raise ValueError(f'No playable voicing for {name}')
    return min(shapes)[1]


def build(events,tuning,duration):
    if not events or len(events)>8192:
        raise ValueError('Provide 1..8192 beats')
    song=g.Song(title='Guitar exercise')
    t=song.tracks[0]
    t.strings=[g.GuitarString(i,n) for i,n in enumerate(tuning,1)]
    t.channel.instrument=33 if len(tuning)==4 else 29
    for i in range(((len(events)+duration-1)//duration)*duration):
        mi,bi=divmod(i,duration)
        if mi and not bi:
            song.newMeasure()
            h=song.measureHeaders[-1]
            h.start=song.measureHeaders[-2].end
            h.number=mi+1
        kw=dict(measure_index=mi,beat_index=bi,duration=duration)
        shape=events[i] if i<len(events) else []
        if not shape:
            apply_event(t,Event(**kw,kind='rest'),False)
        for st,f in shape:
            apply_event(t,Event(**kw,string=st,fret=f),False)
    return song


def register_harmony(mcp,c):
    @mcp.tool('analyze_harmony')
    def analyze_harmony(track_index:int=0,source:str|None=None,
                        engine:Literal['builtin','music21']='builtin')->dict[str,object]:
        """Estimate key, correlation, pitch range and chord labels per measure and meter beat."""
        return analyze(Part(c,track_index,source),engine)

    @mcp.tool('create_guitar_part')
    def create_part(tab:str|None=None,chords:list[str]|None=None,
                    tuning:Literal['standard','eb','drop_d','seven','bass']='standard',
                    pattern:Literal['block','arpeggio','pedal']='block',
                    duration:Literal[1,2,4,8,16,32,64]=8,apply:bool=False)->dict[str,object]:
        """Preview ASCII TAB or chord exercises. apply replaces legacy session. Compact TAB uses 1:5+2:5 - 1:7."""
        if (tab is None)==(chords is None):
            raise ValueError('Provide either tab or chords')
        pitches=TUNINGS[tuning]
        events=[]
        if tab is not None:
            events=parse_tab(tab,len(pitches))
        else:
            if len(chords)>1024:
                raise ValueError('Too many chords')
            for name in chords:
                shape=voicing(name,pitches)
                if pattern=='block':
                    events.append(shape)
                elif pattern=='arpeggio':
                    events.extend([[pos] for pos in shape])
                else:
                    events.extend([[shape[0]],[shape[0]],shape,[]])
        song=build(events,pitches,duration)
        if apply:
            c.current_song=song
        return dict(status='success',applied=apply,events=events,measures=len(song.measureHeaders))
