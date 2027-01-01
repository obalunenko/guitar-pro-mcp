"""Native GP8 archive operations, independent of the legacy GP3-5 session."""
import os
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from pathlib import Path
from project_io import write_project, audio_features
from fractions import Fraction
from typing import Literal
from pydantic import Field, model_validator
from editor import Strict
from rse import read, one, children, text, set_text, tracks, SCORE

TEMPLATE = Path(os.environ.get('GP8_TEMPLATE', Path(__file__).with_name('template.gp'))).expanduser()
VALUES = {1:'Whole',2:'Half',4:'Quarter',8:'Eighth',16:'16th',32:'32nd',64:'64th'}
KINDS = ('Bar','Voice','Beat','Note','Rhythm')
STANDARD = [64,59,55,50,45,40]
INSTRUMENTS = {
    'electric': ('Electric Guitar', 29, STANDARD),
    'seven': ('7-string Guitar', 29, STANDARD + [35]),
    'eight': ('8-string Guitar', 29, STANDARD + [35,30]),
    'bass': ('Electric Bass', 33, [43,38,33,28]),
    'bass5': ('5-string Bass', 33, [43,38,33,28,23]),
    'acoustic': ('Steel Guitar', 25, STANDARD),
    'classical': ('Nylon Guitar', 24, STANDARD),
    'banjo': ('Banjo', 105, [62,59,55,50,67]),
}


def add(parent, tag, value=None, **attrs):
    n=parent.ownerDocument.createElement(tag)
    for k,v in attrs.items():
        n.setAttribute(k,str(v))
    if value is not None:
        set_text(n,str(value))
    parent.appendChild(n)
    return n


def value(node,tag,default=''):
    return text(one(node,tag)) if children(node,tag) else default


def props(node):
    return {p.getAttribute('name'):p for group in children(node,'Properties')
            for p in children(group,'Property')}


def prop(node,name,tag='Enable',v=None):
    p=props(node).get(name)
    if p is None:
        p=add(one(node,'Properties'),'Property',name=name)
    while p.firstChild:
        p.removeChild(p.firstChild)
    return add(p,tag,v)


def tuning(t):
    staves=children(one(t,'Staves'),'Staff')
    if len(staves)!=1 or 'Tuning' not in props(staves[0]):
        raise ValueError('Select a single-staff fretted track')
    p=props(staves[0])
    return [int(s) for s in value(p['Tuning'],'Pitches').split()][::-1]


def partial_capo(t):
    staff = one(one(t, 'Staves'), 'Staff')
    properties = props(staff)
    amount = int(value(properties['PartialCapoFret'], 'Fret', '0')) if 'PartialCapoFret' in properties else 0
    mask = value(properties['PartialCapoStringFlags'], 'Bitset') if 'PartialCapoStringFlags' in properties else ''
    strings = [i for i, flag in enumerate(mask, 1) if flag == '1']
    return dict(fret=amount, strings=strings)


def capo(t):
    p=props(one(one(t,'Staves'),'Staff'))
    partial = partial_capo(t)
    if partial['fret'] and partial['strings']:
        raise ValueError('Remove partial capo with set_capo before recalculating pitches')
    return int(value(p['CapoFret'],'Fret','0')) if 'CapoFret' in p else 0


def pitch(n,t,string,fret):
    staff=one(one(t,'Staves'),'Staff')
    p=props(staff)
    pitches=tuning(t)
    if not 1<=string<=len(pitches) or fret<0 or fret+capo(t)>int(value(p['FretCount'],'Number','24') if 'FretCount' in p else 24):
        raise ValueError('String or fret outside track range')
    midi=pitches[string-1]+fret+capo(t)
    if midi>127:
        raise ValueError('Pitch outside MIDI range')
    prop(n,'String','String',len(pitches)-string)
    prop(n,'Fret','Fret',fret)
    prop(n,'Midi','Number',midi)
    shift=0
    if children(t,'Transpose'):
        tr=one(t,'Transpose')
        shift=int(value(tr,'Octave','0'))*12+int(value(tr,'Chromatic','0'))
    for key,num in [('ConcertPitch',midi),('TransposedPitch',midi-shift)]:
        pc='C C# D D# E F F# G G# A A# B'.split()[num%12]
        q=prop(n,key,'Pitch')
        add(q,'Step',pc[0])
        add(q,'Accidental',pc[1:])
        add(q,'Octave',num//12)


class Curve8(Strict):
    """Semitone curve with a middle plateau. Offsets are percentages."""
    start: float = Field(0,ge=-24,le=24)
    middle: float = Field(ge=-24,le=24)
    end: float = Field(0,ge=-24,le=24)
    offset1: int = Field(50,ge=0,le=100)
    offset2: int = Field(50,ge=0,le=100)

    def attributes(self):
        if self.offset1>self.offset2:
            raise ValueError('Reversed curve offsets')
        return dict(originValue=self.start*50, middleValue=self.middle*50,
                    destinationValue=self.end*50, originOffset=0,
                    middleOffset1=self.offset1, middleOffset2=self.offset2, destinationOffset=100)


class Tuplet8(Strict):
    num: int = Field(ge=2,le=32)
    den: int = Field(ge=1,le=32)


SLIDES = {'shift':1,'legato':2,'out_down':4,'out_up':8,
          'into_below':16,'into_above':32,'pick_down':64,'pick_up':128}


class Note8(Strict):
    string:int=Field(ge=1,le=12,description='1 = highest string')
    fret:int=Field(ge=0,le=36)
    palm_mute:bool=False
    tapping:bool=False
    dead:bool=False
    vibrato:bool|Literal['Slight','Wide']=False
    tie:Literal['start','continue','end']|None=None
    trill_fret:int|None=Field(None,ge=0,le=36)
    bend_curve:Curve8|None=None
    legato:bool=False
    ghost:bool=False
    accent:bool=False
    staccato:bool=False
    let_ring:bool=False
    slide:Literal['shift','legato','out_down','out_up','into_below','into_above','pick_down','pick_up']|None=None
    harmonic:Literal['Natural','Artificial','Pinch','Tap','Semi']|None=None
    harmonic_interval:float|None=Field(None,ge=0,le=36)
    bend:float|None=Field(None,ge=0,le=12,description='Rise in semitones')
    def build(self,n,t):
        add(n,'InstrumentArticulation',0)
        if self.vibrato: add(n,'Vibrato','Slight' if self.vibrato is True else self.vibrato)
        if self.tie:
            add(n,'Tie',origin=str(self.tie!='end').lower(),destination=str(self.tie!='start').lower())
        if self.let_ring: add(n,'LetRing')
        if self.ghost: add(n,'AntiAccent','Normal')
        if self.accent or self.staccato: add(n,'Accent',8*self.accent+self.staccato)
        add(n,'Properties')
        pitch(n,t,self.string,self.fret)
        if self.trill_fret is not None:
            staff=one(one(t,'Staves'),'Staff')
            limit=int(value(props(staff)['FretCount'],'Number','24')) if 'FretCount' in props(staff) else 24
            tr=tuning(t)[self.string-1]+self.trill_fret+capo(t)
            if self.trill_fret==self.fret or self.trill_fret+capo(t)>limit or tr>127:
                raise ValueError('Invalid trill target')
            add(n,'Trill',tr)
        for flag,name in [(self.palm_mute,'PalmMuted'),(self.tapping,'Tapped'),
                          (self.dead,'Muted'),(self.legato,'HopoOrigin')]:
            if flag: prop(n,name)
        if self.slide: prop(n,'Slide','Flags',SLIDES[self.slide])
        if self.harmonic:
            prop(n,'Harmonic')
            interval=self.harmonic_interval
            if interval is None: interval=self.fret if self.harmonic=='Natural' else 12
            prop(n,'HarmonicFret','HFret',interval)
            prop(n,'HarmonicType','HType',self.harmonic)
        curve=self.bend_curve
        if self.bend is not None:
            if curve: raise ValueError('Choose bend or bend_curve')
            curve=Curve8(middle=self.bend/2,end=self.bend)
        if curve:
            if min(curve.start,curve.middle,curve.end)<0 or max(curve.start,curve.middle,curve.end)>12:
                raise ValueError('Bend values must be in 0..12 semitones')
            prop(n,'Bended')
            for k,v in curve.attributes().items():
                prop(n,'Bend'+k[0].upper()+k[1:],'Float',v)


class Beat8(Strict):
    tuplet:Tuplet8|None=None
    grace:Literal['BeforeBeat','OnBeat']|None=None
    whammy:Curve8|None=None
    pick:Literal['Up','Down']|None=None
    brush:Literal['Up','Down']|None=None
    tremolo_picking:Literal[8,16,32]|None=None
    duration:Literal[1,2,4,8,16,32,64]=4
    dotted:bool=False
    notes:list[Note8]=Field(default_factory=list,max_length=12,description='Empty = rest. Multiple notes = chord')
    dip:float|None=Field(None,ge=-24,le=24,description='Whammy excursion in semitones, then return to pitch')
    dynamic:Literal['PPP','PP','P','MP','MF','F','FF','FFF']='F'


    @model_validator(mode='after')
    def techniques(self):
        if not self.notes and (self.grace or self.whammy or self.dip is not None or self.pick or self.brush or self.tremolo_picking):
            raise ValueError('Playing technique on a rest')
        if self.grace and (self.tuplet or self.dotted):
            raise ValueError('Grace beats must be undotted and outside tuplets')
        if self.brush and len(self.notes)<2:
            raise ValueError('Brush requires a chord')
        if self.dip is not None and self.whammy:
            raise ValueError('Choose dip or whammy')
        return self

    def length(self):
        if self.grace: return Fraction(0)
        duration=Fraction(3 if self.dotted else 2,2*self.duration)
        return duration*Fraction(self.tuplet.den,self.tuplet.num) if self.tuplet else duration


class Change(Strict):
    measure:int=Field(ge=0)
    voice:int=Field(0,ge=0,le=3)
    beat:int=Field(ge=0)
    string:int=Field(ge=1,le=12)
    fret:int=Field(ge=0,le=36)
    new_string:int|None=Field(None,ge=1,le=12)


class Score:
    def __init__(self,path):
        self.path=path
        self.doc=read(path)
        self.root=self.doc.documentElement
        self.ts=tracks(self.doc)
        self.master=one(self.root,'MasterBars')
        self.bars=children(self.master,'MasterBar')
        self.table={}
        self.next={}
        for kind in KINDS:
            group=one(self.root,kind+'s')
            self.table[kind]={n.getAttribute('id'):n for n in children(group,kind)}
            self.next[kind]=max(map(int,self.table[kind]),default=-1)+1

    def new(self,kind,copy=None):
        group=one(self.root,kind+'s')
        n=add(group,kind) if copy is None else group.appendChild(copy.cloneNode(True))
        idx=str(self.next[kind])
        self.next[kind]+=1
        n.setAttribute('id',idx)
        self.table[kind][idx]=n
        return n,idx

    def ref(self,parent,field,kind,index,clone=False):
        node=one(parent,field)
        ids=text(node).split()
        if index<0 or index>=len(ids): raise ValueError(f'No {kind} at index {index}')
        if ids[index]=='-1': return None
        n=self.table[kind][ids[index]]
        if clone:
            n,ids[index]=self.new(kind,n)
            set_text(node,' '.join(ids))
        return n

    def bar(self,ti,mi,clone=False):
        if not 0<=ti<len(self.ts) or not 0<=mi<len(self.bars):
            raise ValueError('Invalid measure or track')
        tuning(self.ts[ti])
        idx=sum(len(children(one(t,'Staves'),'Staff')) for t in self.ts[:ti])
        return self.ref(self.bars[mi],'Bars','Bar',idx,clone)

    def describe(self,ti,start,count):
        t=self.ts[ti]
        pitches=tuning(t)
        result=[]
        for mi in range(start,min(start+count,len(self.bars))):
            bar=self.bar(ti,mi)
            for vi,vid in enumerate(value(bar,'Voices').split()):
                if vid=='-1': continue
                voice=self.table['Voice'][vid]
                for bi,bid in enumerate(value(voice,'Beats').split()):
                    b=self.table['Beat'][bid]
                    r=self.table['Rhythm'][one(b,'Rhythm').getAttribute('ref')]
                    notes=[]
                    for nid in value(b,'Notes').split():
                        n=self.table['Note'][nid]
                        p=props(n)
                        notes.append(dict(string=len(pitches)-int(value(p['String'],'String')),
                            fret=int(value(p['Fret'],'Fret')),midi=int(value(p['Midi'],'Number')) if 'Midi' in p else None,
                            effects={k:text(v).strip() or ''.join(text(c) for c in v.childNodes if c.nodeType==1) or True
                                     for k,v in p.items() if k not in ('Midi','Fret','String','ConcertPitch','TransposedPitch')},
                            tie=dict(one(n,'Tie').attributes.items()) if children(n,'Tie') else None,
                            marks={v.tagName:text(v) or True for v in n.childNodes if v.nodeType==1 and v.tagName not in ('Properties','InstrumentArticulation')}))
                    bp=props(b)
                    result.append(dict(
                        tuplet=dict(one(r,'PrimaryTuplet').attributes.items()) if children(r,'PrimaryTuplet') else None,
                        pick=value(bp['PickStroke'],'Direction') if 'PickStroke' in bp else None,
                        brush=value(bp['Brush'],'Direction') if 'Brush' in bp else None,
                        tremolo=value(b,'Tremolo'),measure=mi,voice=vi,beat=bi,time=value(self.bars[mi],'Time'),duration=value(r,'NoteValue'),
                        dots=int(one(r,'AugmentationDot').getAttribute('count') or 1) if children(r,'AugmentationDot') else 0,
                        whammy=dict(one(b,'Whammy').attributes.items()) if children(b,'Whammy') else None,
                        grace=value(b,'GraceNotes'),dynamic=value(b,'Dynamic'),notes=notes))
        return dict(title=value(one(self.root,'Score'),'Title'),measures=len(self.bars),
                    audio_features=audio_features(self.path,self.doc),
                    tracks=[value(track,'Name') for track in self.ts],tuning=pitches,partial_capo=partial_capo(t),beats=result)

    def tied_changes(self, ti, edit):
        """Resolve the complete tie before cloning any shared GPIF references."""
        def lookup(mi, bi):
            voice = self.ref(self.bar(ti, mi), 'Voices', 'Voice', edit.voice)
            if voice is None:
                raise ValueError('No voice in tie chain')
            ids = value(voice, 'Beats').split()
            if bi < 0:
                bi += len(ids)
            if not 0 <= bi < len(ids):
                raise ValueError('Invalid beat in tie chain')
            beat = self.table['Beat'][ids[bi]]
            for nid in value(beat, 'Notes').split():
                note = self.table['Note'][nid]
                if len(tuning(self.ts[ti])) - int(value(props(note)['String'], 'String')) == edit.string:
                    return bi, len(ids), children(note, 'Tie')
            raise ValueError('No note on this string')

        mi, bi = edit.measure, edit.beat
        _, _, ties = lookup(mi, bi)
        if not ties:
            return [edit]
        self.validate_ties(ti, edit.voice)
        while ties and ties[0].getAttribute('destination') == 'true':
            if bi == 0:
                mi -= 1
            bi, _, ties = lookup(mi, bi - 1)
        result = []
        while True:
            bi, size, ties = lookup(mi, bi)
            result.append(edit.model_copy(update=dict(measure=mi, beat=bi)))
            if not ties or ties[0].getAttribute('origin') != 'true':
                return result
            mi, bi = (mi + 1, 0) if bi + 1 == size else (mi, bi + 1)

    def change(self,ti,x):
        bar=self.bar(ti,x.measure,True)
        voice=self.ref(bar,'Voices','Voice',x.voice,True)
        if voice is None: raise ValueError('Empty voice')
        b=self.ref(voice,'Beats','Beat',x.beat,True)
        t=self.ts[ti]
        strings=[len(tuning(t))-int(value(props(self.table['Note'][i])['String'],'String')) for i in value(b,'Notes').split()]
        dest=x.new_string or x.string
        if dest!=x.string and dest in strings: raise ValueError('String occupied')
        n=self.ref(b,'Notes','Note',strings.index(x.string),True)
        if children(n,'Trill'): raise ValueError('Rewrite trill and target together')
        pitch(n,t,dest,x.fret)
        if value(props(n).get('HarmonicType',n),'HType')=='Natural':
            prop(n,'HarmonicFret','HFret',x.fret)

    def replace(self,ti,mi,vi,beats,clone=True):
        bar=self.bar(ti,mi,clone)
        meter=Fraction(value(self.bars[mi],'Time'))
        if beats and beats[-1].grace: raise ValueError('Grace beat needs a following principal beat')
        length=sum(x.length() for x in beats)
        if length!=meter: raise ValueError(f'Measure {mi}: expected {meter}, got {length}')
        ids=value(bar,'Voices').split()
        v,ids[vi]=self.new('Voice')
        set_text(one(bar,'Voices'),' '.join(ids))
        bids=[]
        for x in beats:
            if len({n.string for n in x.notes})!=len(x.notes): raise ValueError('Duplicate string')
            b,bid=self.new('Beat')
            bids.append(bid)
            add(b,'Dynamic',x.dynamic)
            r,rid=self.new('Rhythm')
            add(r,'NoteValue',VALUES[x.duration])
            if x.tuplet: add(r,'PrimaryTuplet',num=x.tuplet.num,den=x.tuplet.den)
            if x.dotted: add(r,'AugmentationDot',count=1)
            add(b,'Rhythm',ref=rid)
            if x.grace: add(b,'GraceNotes',x.grace)
            if x.tremolo_picking: add(b,'Tremolo',f'1/{x.tremolo_picking//4}')
            if x.whammy: add(b,'Whammy',**x.whammy.attributes())
            if x.dip is not None:
                if not x.notes: raise ValueError('Whammy requires a note')
                add(b,'Whammy',originValue=0,middleValue=x.dip*50,destinationValue=0,
                    originOffset=0,middleOffset1=50,middleOffset2=50,destinationOffset=100)
            notes=[]
            for item in x.notes:
                n,i=self.new('Note')
                item.build(n,self.ts[ti])
                notes.append(i)
            if notes: add(b,'Notes',' '.join(notes))
            add(b,'Properties')
            if x.pick: prop(b,'PickStroke','Direction',x.pick)
            if x.brush: prop(b,'Brush','Direction',x.brush)
        add(v,'Beats',' '.join(bids))

    def validate_ties(self,ti,vi):
        pending={}
        for mi in range(len(self.bars)):
            bar=self.bar(ti,mi)
            vids=value(bar,'Voices').split()
            if vi>=len(vids) or vids[vi]=='-1':
                if pending: raise ValueError('Tie crosses an empty measure')
                continue
            voice=self.table['Voice'][vids[vi]]
            for bid in value(voice,'Beats').split():
                beat=self.table['Beat'][bid]
                origins={}
                destinations={}
                for nid in value(beat,'Notes').split():
                    note=self.table['Note'][nid]
                    if not children(note,'Tie'): continue
                    tie=one(note,'Tie')
                    p=props(note)
                    string=value(p['String'],'String')
                    fret=value(p['Fret'],'Fret')
                    if tie.getAttribute('origin')=='true': origins[string]=fret
                    if tie.getAttribute('destination')=='true': destinations[string]=fret
                if pending!=destinations:
                    raise ValueError(f'Unmatched tie in measure {mi}. Match string and fret on adjacent beats')
                pending=origins
        if pending: raise ValueError('Tie has no destination')

    def compact(self):
        """Trace shared GPIF graph from every staff and voice without renumbering IDs."""
        live = {kind:set() for kind in KINDS}
        for kind in KINDS:
            if len(self.table[kind]) != len(children(one(self.root,kind+'s'),kind)):
                raise ValueError(f'Duplicate {kind} IDs')
        for master in self.bars:
            live['Bar'].update(value(master,'Bars').split())
        for kind, child in [('Bar','Voice'),('Voice','Beat'),('Beat','Note')]:
            for key in live[kind] - {'-1'}:
                if key not in self.table[kind]:
                    raise ValueError(f'Missing {kind} {key}')
                parent = self.table[kind][key]
                live[child].update(value(parent,child+'s').split())
                if kind == 'Beat':
                    live['Rhythm'].add(one(parent,'Rhythm').getAttribute('ref'))
        removed = {}
        for kind, table in self.table.items():
            if live[kind] - {'-1'} - table.keys():
                raise ValueError(f'Broken {kind} reference')
            unused = table.keys() - live[kind]
            removed[kind] = len(unused)
            for key in unused:
                node = table.pop(key)
                node.parentNode.removeChild(node)
        return removed

    def save(self,dst, *, track_history=True):
        target=Path(dst)
        if target.suffix.lower()!='.gp': raise ValueError('Use .gp')
        def verify(path):
            if len(Score(path).bars) != len(self.bars):
                raise ValueError("Verification failed")
        write_project(self.path, target, self.doc, verify, track_history=track_history)
        return dict(status='success',path=str(target),measures=len(self.bars))


@contextmanager
def blank_score(instrument='electric'):
    if instrument == 'electric' and (TEMPLATE.is_file() or os.getenv('GP8_TEMPLATE')):
        yield Score(TEMPLATE)
        return
    import guitarpro
    from formats import convert
    with TemporaryDirectory() as folder:
        legacy = Path(folder) / 'empty.gp5'
        native = Path(folder) / 'empty.gp'
        song = guitarpro.models.Song()
        name, program, pitches = INSTRUMENTS[instrument]
        song.tracks[0].name = name
        song.tracks[0].channel.instrument = program
        # GP5 only supports seven strings. Install the full tuning in GPIF.
        song.tracks[0].strings = [guitarpro.models.GuitarString(i, v)
                                  for i,v in enumerate(pitches[:7], 1)]
        guitarpro.write(song, str(legacy))
        convert(legacy, native)
        score = Score(native)
        autos = one(one(score.root, 'MasterTrack'), 'Automations')
        for duplicate in children(autos, 'Automation')[1:]:
            autos.removeChild(duplicate)
        if program != 29:
            yield score
            return
        track = score.ts[0]
        set_text(one(track, 'AudioEngineState'), 'RSE')
        sound = one(one(track, 'Sounds'), 'Sound')
        engine = add(sound, 'RSE')
        add(engine, 'SoundbankPatch', 'Classic-Guitar')
        add(engine, 'EffectChain')
        yield score


def register_gp8(mcp):
    @mcp.tool()
    def compact_gp8_score(file_path:str, output_path:str|None=None)->dict:
        """Preview unreachable GPIF nodes. Supply a new .gp path to remove them without changing live IDs or assets."""
        score = Score(file_path)
        removed = score.compact()
        result = score.save(output_path) if output_path else dict(status='success')
        return dict(result, removed=removed)

    @mcp.tool()
    def read_gp8_score(file_path:str,track_index:int=Field(0,ge=0),start:int=Field(0,ge=0),
                       count:int=Field(16,ge=1,le=256))->dict:
        """Read native GP8 guitar notes, effects and rests. All indices zero-based except strings. Grace beats count separately."""
        return dict(status='success',data=Score(file_path).describe(track_index,start,count))

    @mcp.tool()
    def edit_gp8_notes(file_path:str,output_path:str,changes:list[Change],track_index:int=Field(0,ge=0))->dict:
        """Change frets or strings of existing guitar notes in a new GP8 copy, keeping articulation and RSE. Use read_gp8_score indices."""
        if not changes: raise ValueError('Supply at least one edit')
        s=Score(file_path)
        for item in changes:
            for linked in s.tied_changes(track_index, item):
                s.change(track_index, linked)
        for voice in {item.voice for item in changes}:
            s.validate_ties(track_index, voice)
        return s.save(output_path)

    @mcp.tool()
    def write_gp8_bars(file_path:str,output_path:str,bars:list[list[Beat8]],start:int=Field(0,ge=0),
                       track_index:int=Field(0,ge=0),voice:int=Field(0,ge=0,le=3),allow_lossy:bool=False)->dict:
        """Replace one entire voice in consecutive existing GP8 measures. Replaces its old beat markings. Use [] for notes of a rest. Set allow_lossy only after checking audio sync risks. Write to a new path."""
        if not bars: raise ValueError('Supply bars')
        s=Score(file_path)
        features = audio_features(file_path, s.doc)
        if features and not allow_lossy:
            raise ValueError(f"Check {features} before replacing beats. Retry with allow_lossy=true")
        for i,beats in enumerate(bars,start): s.replace(track_index,i,voice,beats)
        s.validate_ties(track_index,voice)
        return s.save(output_path)

    @mcp.tool()
    def create_gp8_score(output_path:str,bars:list[list[Beat8]],title:str='Electric Guitar',
                         artist:str='',tempo:int=Field(120,ge=20,le=400),
                         tuning_high_first:list[int]|None=None,numerator:int=Field(4,ge=1,le=32),
                         denominator:Literal[2,4,8,16]=4,
                         instrument:Literal['electric','seven','eight','bass','bass5','acoustic','classical','banjo']='electric')->dict:
        """Create a native fretted score. Electric uses GP8_TEMPLATE when available. Other presets use alphaTab. Each bar is a list of beats. Supply complete bars, including explicit rests."""
        if not bars: raise ValueError('Supply bars')
        label, _, default = INSTRUMENTS[instrument]
        pitches = default if tuning_high_first is None else tuning_high_first
        if instrument == 'electric' and len(pitches) in (7, 8):
            instrument = 'seven' if len(pitches) == 7 else 'eight'
            label, _, default = INSTRUMENTS[instrument]
        if len(pitches) != len(default) or any(not 0 <= p <= 127 for p in pitches):
            raise ValueError(f'Expected {len(default)} MIDI pitches for {instrument}')
        if title == 'Electric Guitar':
            title = label
        with blank_score(instrument) as s:
            return populate(output_path, s, bars, title, artist, tempo, pitches, numerator, denominator)

    def populate(output_path, s, bars, title, artist, tempo, pitches, numerator, denominator):
        if audio_features(s.path, s.doc):
            raise ValueError("Use a blank template without backing audio or sync points")
        if len(s.ts)!=1 or len(s.bars)!=1 or len(tuning(s.ts[0]))!=min(7,len(pitches)):
            raise ValueError('Expected one matching fretted track and one bar')
        score=one(s.root,'Score')
        set_text(one(score,'Title'),title)
        set_text(one(score,'Artist'),artist)
        tempo_node=one(one(one(s.root,'MasterTrack'),'Automations'),'Automation')
        set_text(one(tempo_node,'Value'),f'{tempo} 2')
        if children(tempo_node,'Text'): set_text(one(tempo_node,'Text'),'')
        staff=one(one(s.ts[0],'Staves'),'Staff')
        set_text(one(props(staff)['Tuning'],'Pitches'),' '.join(map(str,pitches[::-1])))
        properties = props(staff)
        if 'PartialCapoStringFlags' in properties and len(pitches) != 6:
            set_text(one(properties['PartialCapoStringFlags'],'Bitset'), '0'*len(pitches))
        if pitches != STANDARD and children(properties['Tuning'],'Label'):
            set_text(one(properties['Tuning'],'Label'), 'Custom')
        if children(one(staff,'Properties'),'Name'):
            set_text(one(one(staff,'Properties'),'Name'),'Standard' if pitches==STANDARD else 'Custom')
        if pitches==STANDARD:
            for n in [props(staff).get('TuningFlat'),*children(props(staff)['Tuning'],'Flat')]:
                if n is None: continue
                n.parentNode.removeChild(n)
        master=s.bars[0]
        set_text(one(master,'Time'),f'{numerator}/{denominator}')
        clef = value(s.bar(0,0), 'Clef', 'G2') if s.table['Bar'] else 'G2'
        s.master.removeChild(master)
        s.bars=[]
        for kind in KINDS:
            group=one(s.root,kind+'s')
            for node in list(group.childNodes): group.removeChild(node)
            s.table[kind]={}
            s.next[kind]=0
        for mi,beats in enumerate(bars):
            h=s.master.appendChild(master.cloneNode(True))
            s.bars.append(h)
            b,idx=s.new('Bar')
            set_text(one(h,'Bars'),idx)
            add(b,'Clef',clef)
            add(b,'Voices','-1 -1 -1 -1')
            s.replace(0,mi,0,beats,clone=False)
        s.validate_ties(0,0)
        return s.save(output_path, track_history=False)
