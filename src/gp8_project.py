"""Native project edits. All indexes refer to the result of preceding operations."""
from typing import Literal
from pydantic import Field
from editor import Strict
from gp8 import Score, add, value, props, tuning, pitch
from rse import one, children, set_text
from project_io import audio_features

FIELDS = ('Title','SubTitle','Artist','Album','Music','Words','Copyright','Tabber','Notices')


class Metadata(Strict):
    title: str | None = None
    subtitle: str | None = None
    artist: str | None = None
    album: str | None = None
    music: str | None = None
    words: str | None = None
    copyright: str | None = None
    tabber: str | None = None
    notices: str | None = None


class TrackEdit(Strict):
    index: int = Field(ge=0, description="Existing track or source to clone")
    add: bool = False
    name: str | None = Field(None, min_length=1)
    tuning_high_first: list[int] | None = None
    transpose: int = Field(0, ge=-36, le=36, description="Shift existing frets by semitones")


class BarEdit(Strict):
    index: int = Field(ge=0)
    tempo: int | None = Field(None, ge=20, le=400)
    time: tuple[int, Literal[1,2,4,8,16,32]] | None = None
    section: str | None = None
    letter: str = ""
    accidentals: int | None = Field(None, ge=-7, le=7)
    minor: bool = False


def put(node, tag, data):
    if children(node, tag):
        set_text(one(node, tag), str(data))
    else:
        add(node, tag, data)


def empty_bar(s, clef):
    bar, idx = s.new('Bar')
    add(bar, 'Clef', clef)
    add(bar, 'Voices', '-1 -1 -1 -1')
    return idx


def clone_track(s, source):
    track = source.cloneNode(True)
    master = one(s.root,'MasterTrack')
    ids = [t.getAttribute('id') for t in s.ts]
    if children(master,'Tracks') and value(master,'Tracks').split() != ids:
        raise ValueError('Unsupported master track ordering')
    idx = str(max(map(int,ids))+1)
    track.setAttribute('id',idx)
    initial = [a.cloneNode(True) for group in children(track,'Automations')
               for a in children(group,'Automation') if value(a,'Type')=='Sound'
               and value(a,'Bar','0')=='0' and float(value(a,'Position','0'))==0]
    for tag in ('Lyrics','Automations','SystemsLayout'):
        for node in children(track,tag):
            track.removeChild(node)
    for node in list(track.getElementsByTagName('Automations')):
        node.parentNode.removeChild(node)
    if initial:
        add(track,'Automations').appendChild(initial[0])
    put(track,'PlaybackState','Default')
    put(track,'ForcedSound',-1)
    used = {(int(value(c,'Port','0')),int(value(c,k,'0'))) for t in s.ts
            for c in children(t,'MidiConnection') for k in ('PrimaryChannel','SecondaryChannel')}
    if children(track,'MidiConnection'):
        c = one(track,'MidiConnection')
        for port in range(64):
            free = [i for i in range(16) if i!=9 and (port,i) not in used]
            if len(free)>=2:
                put(c,'Port',port)
                put(c,'PrimaryChannel',free[0])
                put(c,'SecondaryChannel',free[1])
                break
        else:
            raise ValueError('No free MIDI channels')
    for h in s.bars:
        put(h,'Bars',value(h,'Bars')+' '+empty_bar(s,'G2'))
    one(s.root,'Tracks').appendChild(track)
    put(master,'Tracks',' '.join(ids+[idx]))
    s.ts.append(track)
    return track


def edit_track(s,x):
    if x.index >= len(s.ts):
        raise ValueError('Invalid track index')
    t = s.ts[x.index]
    old = tuning(t)
    if x.add:
        if x.transpose:
            raise ValueError('Cannot transpose an empty track')
        t = clone_track(s,t)
    if x.name or x.add:
        name = x.name or 'Solo'
        put(t,'Name',name)
        put(t,'ShortName',name[:10])
    if x.tuning_high_first is not None:
        pitches = x.tuning_high_first
        if len(pitches)!=len(old) or any(not 0<=v<=127 for v in pitches):
            raise ValueError('Keep string count and use MIDI pitches 0..127')
        staff = one(one(t,'Staves'),'Staff')
        put(props(staff)['Tuning'],'Pitches',' '.join(map(str,reversed(pitches))))
        put(one(staff,'Properties'),'Name','Custom')
    if x.add or (not x.transpose and x.tuning_high_first is None):
        return
    # Detach shared references before rewriting pitches for just one track.
    for mi in range(len(s.bars)):
        bar = s.bar(x.index,mi,True)
        for vi in range(len(value(bar,'Voices').split())):
            voice = s.ref(bar,'Voices','Voice',vi,True)
            if voice is None:
                continue
            for bi in range(len(value(voice,'Beats').split())):
                beat = s.ref(voice,'Beats','Beat',bi,True)
                for ni in range(len(value(beat,'Notes').split())):
                    note = s.ref(beat,'Notes','Note',ni,True)
                    p = props(note)
                    if children(note,'Trill') or 'Harmonic' in p:
                        raise ValueError('Retuning trills or harmonics requires manual review')
                    string = len(old)-int(value(p['String'],'String'))
                    pitch(note,t,string,int(value(p['Fret'],'Fret'))+x.transpose)


def append_bar(s):
    prev = s.bars[-1]
    h = add(s.master,'MasterBar')
    for tag in ('Key','Time','TripletFeel'):
        for node in children(prev,tag):
            h.appendChild(node.cloneNode(True))
    ids = [empty_bar(s,value(s.table['Bar'][idx],'Clef','G2'))
           for idx in value(prev,'Bars').split()]
    add(h,'Bars',' '.join(ids))
    s.bars.append(h)


def edit_bar(s,x):
    if x.index >= len(s.bars):
        raise ValueError('Invalid measure index')
    h = s.bars[x.index]
    if x.time is not None:
        if not 1<=x.time[0]<=64:
            raise ValueError('Invalid numerator')
        meter = '%d/%d' % x.time
        if meter!=value(h,'Time'):
            for idx in value(h,'Bars').split():
                if any(v!='-1' for v in value(s.table['Bar'][idx],'Voices').split()):
                    raise ValueError('Change meter on empty bars only')
            put(h,'Time',meter)
    if x.section is not None:
        for old in children(h,'Section'):
            h.removeChild(old)
        if x.section:
            section = add(h,'Section')
            add(section,'Letter',x.letter)
            add(section,'Text',x.section)
    if x.accidentals is not None:
        key = one(h,'Key') if children(h,'Key') else add(h,'Key')
        put(key,'AccidentalCount',x.accidentals)
        put(key,'Mode','Minor' if x.minor else 'Major')
    if x.tempo is not None:
        autos = one(one(s.root,'MasterTrack'),'Automations')
        for a in children(autos,'Automation'):
            if value(a,'Type')=='Tempo' and int(value(a,'Bar','0'))==x.index and float(value(a,'Position','0'))==0:
                autos.removeChild(a)
        a = add(autos,'Automation')
        for k,v in [('Type','Tempo'),('Linear','false'),('Bar',x.index),('Position',0),
                    ('Visible','true'),('Text',''),('Value',f'{x.tempo} 2')]:
            add(a,k,v)
        for b in children(autos,'Automation'):
            if int(value(b,'Bar','0'))>x.index or (int(value(b,'Bar','0'))==x.index and float(value(b,'Position','0'))>0):
                autos.insertBefore(a,b)
                break


def project_info(s):
    score = one(s.root,'Score')
    return dict(metadata={k.lower():value(score,k) for k in FIELDS},
                tracks=[dict(name=value(t,'Name'),id=t.getAttribute('id')) for t in s.ts],
                bars=[dict(time=value(h,'Time'),section=value(one(h,'Section'),'Text') if children(h,'Section') else '')
                      for h in s.bars],
                tempos=[dict(bar=int(value(a,'Bar','0')),position=value(a,'Position','0'),value=value(a,'Value'))
                        for a in one(s.root,'MasterTrack').getElementsByTagName('Automation') if value(a,'Type')=='Tempo'])


def register_project(mcp):
    @mcp.tool()
    def get_gp8_project(file_path:str)->dict:
        """Read metadata, track order, meters, sections and tempo map without loading a legacy session."""
        return dict(status='success',data=project_info(Score(file_path)))

    @mcp.tool()
    def edit_gp8_project(file_path:str,output_path:str,metadata:Metadata|None=None,
                         tracks:list[TrackEdit]|None=None,append_bars:int=Field(0,ge=0,le=512),
                         bars:list[BarEdit]|None=None,allow_lossy:bool=False)->dict:
        """Write a new GP8. Tracks first (add=true clones an empty fretted part), then append empty measures, then apply bar edits. Zero-based indices. Retuning keeps frets. Meter changes require empty bars."""
        s = Score(file_path)
        if audio_features(file_path,s.doc) and not allow_lossy and (append_bars or any(b.time or b.tempo for b in bars or [])):
            raise ValueError('Review audio synchronization before setting allow_lossy=true')
        if metadata:
            for k in FIELDS:
                v = getattr(metadata,k.lower())
                if v is not None:
                    put(one(s.root,'Score'),k,v)
        for x in tracks or []:
            edit_track(s,x)
        for _ in range(append_bars):
            append_bar(s)
        for x in bars or []:
            edit_bar(s,x)
        staves = sum(len(children(one(t,'Staves'),'Staff')) for t in s.ts)
        for h in s.bars:
            ids = value(h,'Bars').split()
            if len(ids)!=staves or any(i not in s.table['Bar'] for i in ids):
                raise ValueError('Inconsistent bar references')
        return s.save(output_path)
