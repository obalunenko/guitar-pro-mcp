"""Fretted MusicXML and compressed MXL. Timing in quarter-note divisions."""
from fractions import Fraction
from math import lcm
from zipfile import ZipFile, ZIP_DEFLATED
from pathlib import Path
from xml.etree import ElementTree as E
import guitarpro.models as g
from positions import Part
from fretboard import candidates, Hit
from project_io import staged
from gp8 import value, one, children, VALUES, props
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
        dots = int(dot[0].getAttribute('count') or 1) if dot else 0
        if not 0 <= dots <= 3:
            raise ValueError('Use at most three dots')
        ratio = Fraction(1)
        for tag in ('PrimaryTuplet','SecondaryTuplet'):
            for item in children(r,tag):
                ratio *= Fraction(int(item.getAttribute('num')),int(item.getAttribute('den')))
        return d,dots,(ratio.numerator,ratio.denominator)
    dur=b.raw.duration
    return dur.value,dur.isDotted,(dur.tuplet.enters,dur.tuplet.times)


def xml_part(p):
    root=E.Element('score-partwise',version='4.0')
    item=node(node(root,'part-list'),'score-part',id='P1')
    node(item,'part-name',value(p.track,'Name') if p.score else p.track.name)
    part=node(root,'part',id='P1')
    ties=set()
    origins=set()
    tempos = {}
    if p.score:
        for a in one(p.score.root, 'MasterTrack').getElementsByTagName('Automation'):
            if value(a, 'Type') == 'Tempo':
                bar = int(value(a, 'Bar', '0'))
                num, den = signature(p, bar)
                tick = round(float(value(a, 'Position', '0')) * 3840 * num / den)
                tempos[bar, tick] = round(float(value(a, 'Value').split()[0]))
    else:
        tempos[0, 0] = p.song.tempo
        for frame in p.frames:
            change = frame.raw.effect.mixTableChange
            if change and change.tempo:
                tempos[frame.measure, frame.start] = change.tempo.value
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
        scale = lcm(*(Fraction(b.length).denominator for b in grouped[i]))
        if scale > 10000:
            raise ValueError('Excessive rhythmic resolution')
        node(a,'divisions',960*scale)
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
            if p.capo:
                node(st,'capo',p.capo)
        for (bar, tick), bpm in sorted(tempos.items()):
            if bar == i:
                sound = node(m, 'sound', tempo=str(bpm))
                if tick:
                    node(sound, 'offset', int(tick)*scale)
        cursor=0
        for b in reversed(grouped[i]):
            if b.start==0 and cursor:
                node(node(m,'backup'),'duration',cursor)
                cursor=0
            if b.length <= 0:
                raise ValueError('Grace notes require explicit conversion')
            cursor+=int(b.length*scale)
            d,dot,tup=notation(p,b)
            for j,n in enumerate(b.notes or [None]):
                x=node(m,'note')
                if j:
                    node(x,'chord')
                if n:
                    spell(node(x,'pitch'),n.midi)
                else:
                    node(x,'rest')
                node(x,'duration',int(b.length*scale))
                kinds=[k for k,on in [('stop',n and n.tied),('start',id(n) in origins)] if on]
                for k in kinds:
                    node(x,'tie',type=k)
                node(x,'voice',b.voice+1)
                node(x,'type',TYPES[d])
                for _ in range(dot):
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
                    if p.score:
                        marks=props(n.raw)
                        natural=value(marks['HarmonicType'],'HType')=='Natural' if 'HarmonicType' in marks else False
                        bend=float(value(marks['BendDestinationValue'],'Float','0'))/50 if 'BendDestinationValue' in marks else 0
                        staccato=bool(int(value(n.raw,'Accent','0'))&1)
                        tap='Tapped' in marks
                        finger=value(n.raw,'LeftFingering')
                        finger=' IMAC'.find(finger) if finger else 0
                    else:
                        e=n.raw.effect
                        natural=isinstance(e.harmonic,g.NaturalHarmonic)
                        bend=e.bend.points[-1].value/2 if e.bend and e.bend.points else 0
                        staccato=e.staccato
                        tap=b.raw.effect.slapEffect==g.SlapEffect.tapping
                        finger=e.leftHandFinger.value
                    if (children(n.raw, 'Vibrato') if p.score else e.vibrato):
                        node(tech, 'other-technical', 'vibrato')
                    if ('PalmMuted' in marks if p.score else e.palmMute):
                        node(tech, 'other-technical', 'palm mute')
                    if natural:
                        node(node(tech,'harmonic'),'natural')
                    if bend>0:
                        node(node(tech,'bend'),'bend-alter',bend)
                    if tap:
                        node(tech,'tap','T')
                    if finger>0:
                        node(tech,'fingering',finger)
                    accent = bool(int(value(n.raw,'Accent','0')) & 8) if p.score else e.accentuatedNote
                    ghost = bool(children(n.raw,'AntiAccent')) if p.score else e.ghostNote
                    dead = 'Muted' in marks if p.score else n.raw.type == g.NoteType.dead
                    ringing = bool(children(n.raw,'LetRing')) if p.score else e.letRing
                    legato = 'HopoOrigin' in marks if p.score else e.hammer
                    for flag, label in [(ghost,'ghost note'), (dead,'dead note'),
                                        (ringing,'let ring'), (legato,'legato origin')]:
                        if flag:
                            node(tech,'other-technical',label)
                    if staccato or accent:
                        articulations = node(nt,'articulations')
                        if staccato:
                            node(articulations,'staccato')
                        if accent:
                            node(articulations,'accent')
    return root


def export_part(p,path,others=()):
    root=xml_part(p)
    for i,other in enumerate(others,2):
        tree=xml_part(other)
        desc=tree.find('part-list/score-part')
        part=tree.find('part')
        desc.set('id',f'P{i}')
        part.set('id',f'P{i}')
        root.find('part-list').append(desc)
        root.append(part)
    with staged(path) as tmp:
        data = E.tostring(root,encoding='utf-8',xml_declaration=True)
        if Path(path).suffix.lower() == '.mxl':
            container = E.Element('container',version='1.0')
            node(node(container,'rootfiles'),'rootfile', **{'full-path':'score.musicxml',
                 'media-type':'application/vnd.recordare.musicxml+xml'})
            with ZipFile(tmp,'x') as archive:
                archive.writestr('mimetype','application/vnd.recordare.musicxml')
                archive.writestr('META-INF/container.xml',E.tostring(container,encoding='utf-8'))
                archive.writestr('score.musicxml',data,compress_type=ZIP_DEFLATED)
        else:
            tmp.write_bytes(data)


def parse_xml(stream):
    data = stream.read(16000001)
    if len(data)>16000000 or b'<!ENTITY' in data.upper() or b'\0' in data:
        raise ValueError('Unsupported XML size, encoding or entities')
    return E.fromstring(data)


def xml_root(path):
    if Path(path).suffix.lower() != '.mxl':
        with open(path,'rb') as stream:
            return parse_xml(stream)
    with ZipFile(path) as archive:
        if len(set(archive.namelist())) != len(archive.namelist()):
            raise ValueError('Duplicate MXL entries')
        with archive.open('META-INF/container.xml') as stream:
            rootfile = parse_xml(stream).find('.//{*}rootfile')
        if rootfile is None or not rootfile.get('full-path'):
            raise ValueError('Missing MXL rootfile')
        # Never extract archive paths onto the filesystem.
        with archive.open(rootfile.get('full-path')) as stream:
            return parse_xml(stream)


def read_part(path,index):
    root = xml_root(path)
    parts=root.findall('part')
    if root.tag!='score-partwise' or not 0<=index<len(parts):
        raise ValueError('Choose a part in score-partwise XML')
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
        capo=int(m.findtext('attributes/staff-details/capo',str(t.offset)))
        if not 0<=capo<=12 or (i and capo!=t.offset):
            raise ValueError('Use a constant full capo')
        t.offset=capo
        tuning=m.findall('attributes/staff-details/staff-tuning')
        if tuning:
            pitches=[unspell(x,'tuning-') for x in sorted(tuning,key=lambda x:-int(x.get('line')))]
            if len(pitches)>7 or (i and pitches!=[x.value for x in t.strings]) or any(not 0<=x<=127 for x in pitches):
                raise ValueError('Use a fixed tuning of up to seven strings')
            t.strings=[g.GuitarString(j,x) for j,x in enumerate(pitches,1)]
        cursor=0
        ends=[0,0]
        tempos = {}
        for x in m:
            sound = x if x.tag == 'sound' else x.find('sound')
            if sound is not None and 'tempo' in sound.attrib:
                offset = sound.findtext('offset', x.findtext('offset','0'))
                where = cursor + Fraction(int(offset)*960, div)
                bpm = round(float(sound.attrib['tempo']))
                if not 1 <= bpm <= 999:
                    raise ValueError('Invalid tempo')
                if i == 0 and where == 0:
                    song.tempo = bpm
                else:
                    tempos[where] = bpm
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
                    [s.value+t.offset for s in t.strings],t.fretCount-t.offset,'lowest_fret') if shape[0][0] not in used),(0,0))
            if st in used or not 1<=st<=len(t.strings) or not 0<=fret<=36 or t.strings[st-1].value+t.offset+fret!=midi:
                raise ValueError('TAB and pitch disagree or pitch unavailable')
            t.fretCount=max(t.fretCount,fret)
            tied=x.find("tie[@type='stop']") is not None
            b.notes.append(g.Note(b,string=st,value=fret,type=g.NoteType.tie if tied else g.NoteType.normal))
            tech=x.find('notations/technical')
            effect=b.notes[-1].effect
            effect.accentuatedNote = x.find('notations/articulations/accent') is not None
            effect.staccato=x.find('notations/articulations/staccato') is not None
            if tech is not None:
                marks = {entry.text for entry in tech.findall('other-technical')}
                effect.ghostNote = 'ghost note' in marks
                effect.letRing = 'let ring' in marks
                effect.hammer = ('legato origin' in marks or tech.find("hammer-on[@type='start']") is not None
                                 or tech.find("pull-off[@type='start']") is not None)
                if 'dead note' in marks and not tied:
                    b.notes[-1].type = g.NoteType.dead
                effect.vibrato = 'vibrato' in marks
                effect.palmMute = 'palm mute' in marks
                if tech.find('harmonic/natural') is not None:
                    effect.harmonic=g.NaturalHarmonic()
                if tech.find('tap') is not None:
                    b.effect.slapEffect=g.SlapEffect.tapping
                if tech.findtext('fingering') in ('1','2','3','4'):
                    effect.leftHandFinger=g.Fingering(int(tech.findtext('fingering')))
                amount=float(tech.findtext('bend/bend-alter','0'))
                if amount:
                    if not 0<amount<=12 or not (amount*2).is_integer():
                        raise ValueError('Unsupported bend amount')
                    effect.bend=g.BendEffect(g.BendType.bend,round(amount*100),
                        [g.BendPoint(0,0),g.BendPoint(12,round(amount*2))])
        for voice in t.measures[i].voices:
            for beat in voice.beats:
                at = beat.start - h.start
                if at in tempos:
                    beat.effect.mixTableChange = g.MixTableChange(
                        tempo=g.MixTableItem(tempos.pop(at)), hideTempo=False)
        if tempos:
            raise ValueError('Tempo change must align with a beat or rest')
    return song


def register_xml(mcp,c):
    @mcp.tool('export_musicxml')
    def export_musicxml(output_path:str,track_index:int=0,source:str|None=None,track_indices:list[int]|None=None)->dict[str,object]:
        """Export selected fretted tracks with TAB, capo and articulations. Use .mxl for compressed MusicXML."""
        ids=track_indices or [track_index]
        export_part(Part(c,ids[0],source),output_path,(Part(c,i,source) for i in ids[1:]))
        return dict(status='success',path=output_path)

    @mcp.tool('import_musicxml')
    def import_musicxml(file_path:str,part_index:int=0,part_indices:list[int]|None=None)->dict[str,object]:
        """Replace legacy session with selected MusicXML or compressed .mxl parts. Save separately as GP5."""
        from types import SimpleNamespace
        from arrange import duplicate
        ids=part_indices or [part_index]
        song=read_part(file_path,ids[0])
        container=SimpleNamespace(song=song,score=None)
        for i in ids[1:]:
            other=read_part(file_path,i)
            if [h.timeSignature for h in song.measureHeaders]!=[h.timeSignature for h in other.measureHeaders]:
                raise ValueError('Match part meters and bar counts')
            ti=duplicate(container,other.tracks[0])
            song.tracks[ti].name=other.tracks[0].name
        for ti in range(len(song.tracks)):
            validate(container,ti)
        c.current_song=song
        return dict(status='success',measures=len(song.measureHeaders))
