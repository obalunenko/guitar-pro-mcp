"""Single guitar part, uncompressed MusicXML. Timing in quarter-note divisions."""
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as E
import guitarpro.models as g
from positions import Part
from fretboard import candidates, Hit
from project_io import staged
from gp8 import value, one, children, VALUES
from arrange import validate

NAMES='C C# D D# E F F# G G# A A# B'.split()
TYPES={1:'whole',2:'half',4:'quarter',8:'eighth',16:'16th',32:'32nd',64:'64th'}


def node(parent,tag,data=None,**attrs):
    x=E.SubElement(parent,tag,**attrs)
    if data is not None:
        x.text=str(data)
    return x


def spell(parent,midi,prefix=''):
    name=NAMES[midi%12]
    node(parent,prefix+'step',name[0])
    if len(name)>1:
        node(parent,prefix+'alter',1)
    node(parent,prefix+'octave',midi//12-1)


def unspell(parent,prefix=''):
    return (12*(int(parent.findtext(prefix+'octave'))+1)
        +NAMES.index(parent.findtext(prefix+'step'))+int(parent.findtext(prefix+'alter','0')))


def signature(part,i):
    if part.score:
        return map(int,value(part.score.bars[i],'Time').split('/'))
    ts=part.track.measures[i].header.timeSignature
    return ts.numerator,ts.denominator.value


def notation(p,b):
    if p.score:
        r=p.score.table['Rhythm'][one(b.raw,'Rhythm').getAttribute('ref')]
        d=next(k for k,v in VALUES.items() if v==value(r,'NoteValue'))
        dot=children(r,'AugmentationDot')
        ratio=children(r,'PrimaryTuplet')
        if children(r,'SecondaryTuplet') or (dot and int(dot[0].getAttribute('count') or 1)>1):
            raise ValueError('Nested tuplets or double dots are unsupported')
        tup=tuple(int(ratio[0].getAttribute(k)) for k in ('num','den')) if ratio else (1,1)
        return d,bool(dot),tup
    dur=b.raw.duration
    return dur.value,dur.isDotted,(dur.tuplet.enters,dur.tuplet.times)


def export_part(p,path):
    root=E.Element('score-partwise',version='4.0')
    item=node(node(root,'part-list'),'score-part',id='P1')
    node(item,'part-name',value(p.track,'Name') if p.score else p.track.name)
    part=node(root,'part',id='P1')
    ties=set()
    origins=set()
    grouped=[[] for _ in range(p.count)]
    for b in reversed(p.frames):
        grouped[b.measure].append(b)
        for n in b.notes:
            key=(b.voice,n.string)
            if key in ties:
                origins.add(id(n))
            ties.discard(key)
            if n.tied:
                ties.add(key)
    for i in range(p.count):
        m=node(part,'measure',number=str(i+1))
        a=node(m,'attributes')
        node(a,'divisions',960)
        num,den=signature(p,i)
        time=node(a,'time')
        node(time,'beats',num)
        node(time,'beat-type',den)
        if i==0:
            clef=node(a,'clef')
            node(clef,'sign','TAB')
            node(clef,'line',min(5,len(p.open)))
            st=node(a,'staff-details')
            node(st,'staff-lines',len(p.open))
            for j,x in enumerate(p.open[::-1],1):
                spell(node(st,'staff-tuning',line=str(j)),x,'tuning-')
        cursor=0
        for b in reversed(grouped[i]):
            if b.start==0 and cursor:
                node(node(m,'backup'),'duration',cursor)
                cursor=0
            if b.length<=0 or int(b.length)!=b.length:
                raise ValueError('Grace or fractional ticks require a different resolution')
            cursor+=int(b.length)
            d,dot,tup=notation(p,b)
            for j,n in enumerate(b.notes or [None]):
                x=node(m,'note')
                if j:
                    node(x,'chord')
                if n:
                    spell(node(x,'pitch'),n.midi)
                else:
                    node(x,'rest')
                node(x,'duration',int(b.length))
                kinds=[k for k,on in [('stop',n and n.tied),('start',id(n) in origins)] if on]
                for k in kinds:
                    node(x,'tie',type=k)
                node(x,'voice',b.voice+1)
                node(x,'type',TYPES[d])
                if dot:
                    node(x,'dot')
                if tup!=(1,1):
                    tm=node(x,'time-modification')
                    node(tm,'actual-notes',tup[0])
                    node(tm,'normal-notes',tup[1])
                if n:
                    nt=node(x,'notations')
                    for k in kinds:
                        node(nt,'tied',type=k)
                    tech=node(nt,'technical')
                    node(tech,'string',n.string)
                    node(tech,'fret',n.fret)
    with staged(path) as tmp:
        E.ElementTree(root).write(tmp,encoding='utf-8',xml_declaration=True)


def read_part(path,index):
    with open(path,'rb') as stream:
        data=stream.read(16000001)
    if len(data)>16000000 or b'<!ENTITY' in data.upper() or b'\0' in data:
        raise ValueError('Unsupported XML size, encoding or entities')
    root=E.fromstring(data)
    parts=root.findall('part')
    if root.tag!='score-partwise' or not 0<=index<len(parts):
        raise ValueError('Choose a part in uncompressed score-partwise XML')
    part=parts[index]
    song=g.Song(title=root.findtext('work/work-title','Imported TAB'))
    t=song.tracks[0]
    t.name=next((x.findtext('part-name','Guitar') for x in root.findall('part-list/score-part')
                 if x.get('id')==part.get('id')),'Guitar')
    div,num,den,transpose=1,4,4,0
    measures=part.findall('measure')
    if not measures:
        raise ValueError('Empty part')
    for i,m in enumerate(measures):
        if i:
            song.newMeasure()
        if m.find('attributes/transpose') is not None:
            transpose=int(m.findtext('attributes/transpose/octave-change','0'))*12+int(
                m.findtext('attributes/transpose/chromatic','0'))
        div=int(m.findtext('attributes/divisions',str(div)))
        num=int(m.findtext('attributes/time/beats',str(num)))
        den=int(m.findtext('attributes/time/beat-type',str(den)))
        if div<=0 or den not in TYPES or not 1<=num<=32:
            raise ValueError('Invalid divisions or meter')
        h=song.measureHeaders[i]
        h.number,h.start=i+1,song.measureHeaders[i-1].end if i else 960
        h.timeSignature=g.TimeSignature(num,g.Duration(den))
        tuning=m.findall('attributes/staff-details/staff-tuning')
        if tuning:
            pitches=[unspell(x,'tuning-') for x in sorted(tuning,key=lambda x:-int(x.get('line')))]
            if len(pitches)>7 or (i and pitches!=[x.value for x in t.strings]) or any(not 0<=x<=127 for x in pitches):
                raise ValueError('Use a fixed tuning of up to seven strings')
            t.strings=[g.GuitarString(j,x) for j,x in enumerate(pitches,1)]
        cursor=0
        ends=[0,0]
        for x in m:
            if x.tag in ('forward','backup'):
                cursor+=Fraction(int(x.findtext('duration'))*960,div)*(1 if x.tag=='forward' else -1)
                continue
            if x.tag!='note':
                continue
            vi=int(x.findtext('voice','1'))-1
            if vi not in (0,1) or x.find('grace') is not None or len(x.findall('dot'))>1:
                raise ValueError('Use two voices, single dots and explicit durations')
            v=t.measures[i].voices[vi]
            ticks=Fraction(int(x.findtext('duration'))*960,div)
            tup=g.Tuplet(int(x.findtext('time-modification/actual-notes','1')),
                         int(x.findtext('time-modification/normal-notes','1')))
            if not tup.isSupported():
                raise ValueError('Unsupported tuplet')
            dur=next((d for d in (g.Duration(k,x.find('dot') is not None,tup) for k in TYPES)
                      if d.time==ticks),None)
            if not dur:
                raise ValueError('Unsupported duration')
            if x.find('chord') is None:
                if cursor!=ends[vi] or cursor+ticks>h.length:
                    raise ValueError('Use explicit rests and complete voice timing')
                b=g.Beat(v,duration=dur,start=h.start+int(cursor),status=g.BeatStatus.normal)
                v.beats.append(b)
                cursor+=ticks
                ends[vi]=cursor
            else:
                if not v.beats or v.beats[-1].duration.time!=ticks or not v.beats[-1].notes:
                    raise ValueError('Inconsistent chord')
                b=v.beats[-1]
            if x.find('rest') is not None:
                if b.notes:
                    raise ValueError('Rest in chord')
                b.status=g.BeatStatus.rest
                continue
            midi=unspell(x.find('pitch'))+transpose
            string=x.findtext('notations/technical/string')
            used={n.string for n in b.notes}
            if string:
                st=int(string)
                fret=int(x.findtext('notations/technical/fret'))
            else:
                st,fret=next((shape[0] for cost,shape in candidates([Hit(0,0,midi)],
                    [s.value for s in t.strings],t.fretCount,'lowest_fret') if shape[0][0] not in used),(0,0))
            if st in used or not 1<=st<=len(t.strings) or not 0<=fret<=36 or t.strings[st-1].value+fret!=midi:
                raise ValueError('TAB and pitch disagree or pitch unavailable')
            t.fretCount=max(t.fretCount,fret)
            tied=x.find("tie[@type='stop']") is not None
            b.notes.append(g.Note(b,string=st,value=fret,type=g.NoteType.tie if tied else g.NoteType.normal))
    return song


def register_xml(mcp,c):
    @mcp.tool('export_musicxml')
    def export_musicxml(output_path:str,track_index:int=0,source:str|None=None)->dict[str,object]:
        """Export one GP8 or legacy fretted part as MusicXML, excluding audio and effects."""
        export_part(Part(c,track_index,source),output_path)
        return dict(status='success',path=output_path)

    @mcp.tool('import_musicxml')
    def import_musicxml(file_path:str,part_index:int=0)->dict[str,object]:
        """Replace legacy session with one uncompressed MusicXML part. Save separately as GP5."""
        from types import SimpleNamespace
        song=read_part(file_path,part_index)
        validate(Part(SimpleNamespace(current_song=song),0),0)
        c.current_song=song
        return dict(status='success',measures=len(song.measureHeaders))
