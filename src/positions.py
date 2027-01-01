"""Read a legacy session or a native project into timed fretboard frames."""
from copy import deepcopy
from fractions import Fraction
from typing import Literal
from editor import track_at
from gp8 import capo, Score, VALUES, tuning, pitch, props, value, children, one
from fretboard import Frame, Hit, Strategy, solve, issues


def rhythm(s,b):
    r=s.table['Rhythm'][one(b,'Rhythm').getAttribute('ref')]
    ticks=Fraction(3840, next(k for k,v in VALUES.items() if v==value(r,'NoteValue')))
    for dot in children(r,'AugmentationDot'):
        ticks *= 2-Fraction(1,2**int(dot.getAttribute('count') or 1))
    for tag in ('PrimaryTuplet','SecondaryTuplet'):
        for ratio in children(r,tag):
            ticks *= Fraction(int(ratio.getAttribute('den')),int(ratio.getAttribute('num')))
    return 0 if children(b,'GraceNotes') else ticks


class Part:
    def __init__(self,c,index,source=None):
        self.c,self.index=c,index
        self.frames=[]
        if source:
            self.score=s=Score(source)
            if not 0<=index<len(s.ts):
                raise ValueError('Unknown track')
            self.track=t=s.ts[index]
            self.open=tuning(t)
            self.count=len(s.bars)
            self.staff=one(one(t,'Staves'),'Staff')
            p=props(self.staff)
            self.capo=capo(t)
            self.limit=int(value(p['FretCount'],'Number','24')) if 'FretCount' in p else 24
            for mi in range(self.count):
                bar=s.bar(index,mi,True)
                for vi in range(len(value(bar,'Voices').split())):
                    v=s.ref(bar,'Voices','Voice',vi,True)
                    if v is None:
                        continue
                    start=0
                    for bi in range(len(value(v,'Beats').split())):
                        b=s.ref(v,'Beats','Beat',bi,True)
                        ns=[]
                        for ni in range(len(value(b,'Notes').split())):
                            n=s.ref(b,'Notes','Note',ni,True)
                            p=props(n)
                            st=len(self.open)-int(value(p['String'],'String'))
                            f=int(value(p['Fret'],'Fret'))
                            tied=any(x.getAttribute('destination')=='true' for x in children(n,'Tie'))
                            ns.append(Hit(st,f,self.open[st-1]+f+self.capo,n,tied,
                                bool(children(n,'Trill') or 'Slide' in p or
                                     ('Harmonic' in p and 'HarmonicType' not in p) or
                                     ('HarmonicType' in p and value(p['HarmonicType'],'HType')
                                      not in ('Artificial','Pinch','Tap','Semi')))))
                            ns[-1].legato = 'HopoOrigin' in p
                        length=rhythm(s,b)
                        self.frames.append(Frame(mi,vi,bi,start,length,ns,b))
                        start+=length
        else:
            self.score=None
            self.song=deepcopy(c.current_song)
            self.track=t=track_at(self.song,index)
            self.capo=t.offset
            if t.isPercussionTrack:
                raise ValueError('Expected fretted track')
            self.open=[x.value for x in t.strings]
            self.limit=t.fretCount
            self.count=len(t.measures)
            for mi,m in enumerate(t.measures):
                for vi,v in enumerate(m.voices):
                    start=0
                    for bi,b in enumerate(v.beats):
                        ns=[Hit(n.string,n.value,self.open[n.string-1]+n.value+self.capo,n,n.type.name=='tie',
                                bool(getattr(n.effect.harmonic,'type',None) in (1,3)
                                     or n.effect.trill or n.effect.slides or n.effect.grace),
                                legato=n.effect.hammer) for n in b.notes]
                        self.frames.append(Frame(mi,vi,bi,start,b.duration.time,ns,b))
                        start+=b.duration.time

    def publish(self,out):
        if self.score:
            if not out:
                raise ValueError('Provide a new .gp output_path')
            for vi in {b.voice for b in self.frames}:
                self.score.validate_ties(self.index,vi)
            self.score.save(out)
        else:
            if out:
                raise ValueError('Save the legacy session separately')
            self.c.current_song=self.song

    def keep_fingering(self,old,apply,out):
        """Update absolute pitches only. Legacy notes already store relative frets."""
        from gp8_project import put
        changes=[]
        for b in self.frames:
            for n in b.notes:
                base=self.open[n.string-1]+self.capo
                midi=base+n.fret
                if not 0<=n.fret<=self.limit-self.capo or not 0<=midi<=127:
                    raise ValueError(f'Fret or pitch outside range in measure {b.measure}')
                if self.score:
                    if children(n.raw,'Trill'):
                        fret=int(value(n.raw,'Trill'))-old[n.string-1]-self.capo
                        if not 0<=fret<=self.limit-self.capo or base+fret>127:
                            raise ValueError('Trill outside range')
                        put(n.raw,'Trill',base+fret)
                    pitch(n.raw,self.track,n.string,n.fret)
                else:
                    for effect in (n.raw.effect.trill,n.raw.effect.grace):
                        if effect and (effect.fret>self.limit or base+effect.fret>127):
                            raise ValueError('Trill or grace note outside range')
                if n.midi!=midi:
                    changes.append(dict(measure=b.measure,voice=b.voice,beat=b.beat,
                        string=n.string,fret=n.fret,old_midi=n.midi,midi=midi))
        if apply:
            self.publish(out)
        return dict(status='success',changes=changes,applied=apply)

    def position(self,strategy,apply,out):
        before=issues(self.frames,len(self.open),5,7)
        path=solve(self.frames,[x+self.capo for x in self.open],self.limit-self.capo,strategy)
        changes=[]
        for b,shape in zip((b for b in self.frames if b.notes),path):
            for n,(st,f) in zip(b.notes,shape):
                if (st,f)!=(n.string,n.fret):
                    changes.append(dict(measure=b.measure,voice=b.voice,beat=b.beat,
                        old=n.data(),string=st,fret=f))
                if self.score:
                    raw=props(n.raw)
                    if 'HarmonicType' in raw and value(raw['HarmonicType'],'HType')=='Tap':
                        interval=float(value(raw['HarmonicFret'],'HFret'))
                        if f+interval>self.limit-self.capo:
                            raise ValueError('Tapped harmonic target exceeds the fretboard')
                n.string,n.fret=st,f
                if self.score:
                    pitch(n.raw,self.track,st,f)
                else:
                    n.raw.string,n.raw.value=st,f
        if apply:
            self.publish(out)
        return dict(status='success',changes=changes,applied=apply,before=before,
                    after=issues(self.frames,len(self.open),5,7))


def register_positions(mcp,c):
    @mcp.tool('get_measures')
    def measures(track_index:int=0,start:int=0,count:int=8,source:str|None=None)->dict[str,object]:
        """Read zero-based bars, rests, voices and offsets at 960 ticks/quarter. Supply source for GP8."""
        p=Part(c,track_index,source)
        if not 0<=start<p.count or count<1:
            raise ValueError('Invalid range')
        return dict(status='success',tuning=p.open,capo=p.capo,frames=[b.data() for b in p.frames if start<=b.measure<start+count])

    @mcp.tool('find_playability_issues')
    def check(track_index:int=0,span:int=5,jump:int=7,source:str|None=None)->dict[str,object]:
        """Report stretches, jumps, capacity and simultaneous string conflicts."""
        p=Part(c,track_index,source)
        return dict(status='success',issues=issues(p.frames,len(p.open),span,jump))

    @mcp.tool('suggest_fingering')
    def suggest(track_index:int=0,strategy:Strategy='phrase_aware',apply:bool=False,
                source:str|None=None,output_path:str|None=None)->dict[str,object]:
        """Preview exact-pitch fingerings. Apply to legacy session or new native GP8 output_path."""
        return Part(c,track_index,source).position(strategy,apply,output_path)

    @mcp.tool('retune_track')
    def retune(tuning_high_first:list[int],track_index:int=0,fret_count:int|None=None,
               strategy:Strategy='phrase_aware',apply:bool=False,source:str|None=None,
               output_path:str|None=None,
               mode:Literal['preserve_pitch','preserve_fingering']='preserve_pitch')->dict[str,object]:
        """Preview a new tuning. preserve_pitch moves notes, preserve_fingering keeps strings and frets and changes pitch."""
        import guitarpro.models as g
        from gp8 import prop
        from gp8_project import put
        p=Part(c,track_index,source)
        limit=p.limit if fret_count is None else fret_count
        if not 1<=len(tuning_high_first)<=(12 if source else 7) or not 1<=limit<=36:
            raise ValueError('Invalid string or fret count')
        if any(not 0<=x<=127 for x in tuning_high_first):
            raise ValueError('Expected MIDI pitches')
        if mode=='preserve_fingering' and len(tuning_high_first)!=len(p.open):
            raise ValueError('Keeping fingering requires the same string count')
        if limit<p.capo or any(base+p.capo>127 for base in tuning_high_first):
            raise ValueError('New fretboard is incompatible with capo')
        if mode=='preserve_pitch' and any(
            n.locked and (n.string>len(tuning_high_first) or p.open[n.string-1]!=tuning_high_first[n.string-1])
            for b in p.frames for n in b.notes
        ):
            raise ValueError('Keep tuning on strings with natural harmonics, legacy taps, slides, grace notes or trills')
        old=p.open
        p.open,p.limit=tuning_high_first,limit
        if source:
            put(props(p.staff)['Tuning'],'Pitches',' '.join(map(str,p.open[::-1])))
            put(one(p.staff,'Properties'),'Name','Custom')
            prop(p.staff,'FretCount','Number',limit)
        else:
            p.track.strings=[g.GuitarString(i,x) for i,x in enumerate(p.open,1)]
            p.track.fretCount=limit
        result=(p.keep_fingering(old,apply,output_path) if mode=='preserve_fingering'
                else p.position(strategy,apply,output_path))
        return dict(result,mode=mode,previous=old,tuning=p.open,fret_count=limit)
