"""Transactional arrangement edits. Keep native nodes, timing, rests and effects."""
from copy import deepcopy
from typing import Literal
import guitarpro as gp
from gp8 import value, one, children, tuning, props
from gp8_project import put, clone_track
from positions import Part, rhythm
from editor import track_at

Action=Literal['duplicate','rhythm','delete_track','copy','repeat','split','split_parts',
               'move','monophonic','merge_voices','delete_notes','import_track']


def duplicate(p,t):
    if p.score:
        clone_track(p.score,t)
        return len(p.score.ts)-1
    used={i for a in p.song.tracks for i in (a.channel.channel,a.channel.effectChannel)}
    free=[i for i in range(64) if i%16!=9 and i not in used]
    if len(free)<2:
        raise ValueError('No MIDI channels available')
    memo={id(t.song):p.song}
    memo.update({id(m.header):h for m,h in zip(t.measures,p.song.measureHeaders)})
    new=deepcopy(t,memo)
    new.channel.channel,new.channel.effectChannel=free[:2]
    new.number=len(p.song.tracks)+1
    new.name+=' copy'
    p.song.tracks.append(new)
    return new.number-1


def copy_bars(p,dest,start,count,at,repeats):
    if at<0 or repeats<1 or at+count*repeats>p.count:
        raise ValueError('Provide sufficient destination measures')
    if p.score:
        s=p.score
        from gp8 import capo
        if tuning(s.ts[dest])!=p.open or capo(s.ts[dest])!=p.capo:
            raise ValueError('Different tunings')
        saved=[s.bar(p.index,i) for i in range(start,start+count)]
        for j in range(count*repeats):
            if value(s.bars[at+j],'Time')!=value(s.bars[start+j%count],'Time'):
                raise ValueError('Meter mismatch')
            put(s.bar(dest,at+j,True),'Voices',value(saved[j%count],'Voices'))
    else:
        t=track_at(p.song,dest)
        if t.strings!=p.track.strings or t.offset!=p.track.offset:
            raise ValueError('Different tunings')
        saved=list(p.track.measures[start:start+count])
        for j in range(count*repeats):
            old=saved[j%count]
            header=t.measures[at+j].header
            if header.timeSignature!=old.header.timeSignature:
                raise ValueError('Meter mismatch')
            m=deepcopy(old,{id(old.track):t,id(old.header):header})
            for v in m.voices:
                for b in v.beats:
                    b.start=header.start+(b.start-old.header.start)
            t.measures[at+j]=m


def grid(p,ti,mi,vi):
    if p.score:
        s=p.score
        bar=s.bar(ti,mi,ti!=p.index)
        v=s.ref(bar,'Voices','Voice',vi,True)
        if v is None:
            return []
        return [s.ref(v,'Beats','Beat',i,True) for i in range(len(value(v,'Beats').split()))]
    return track_at(p.song,ti).measures[mi].voices[vi].beats


def assign(p,b,ns):
    if p.score:
        if ns:
            put(b,'Notes',' '.join(n.getAttribute('id') for n in ns))
        elif children(b,'Notes'):
            b.removeChild(one(b,'Notes'))
    else:
        b.notes=ns
        for n in ns:
            n.beat=b
        b.status=gp.models.BeatStatus.normal if ns else gp.models.BeatStatus.rest


def notes(p,b):
    if p.score:
        return [p.score.table['Note'][i] for i in value(b,'Notes').split()]
    return b.notes


def validate(p,ti):
    if p.score:
        for vi in range(4):
            p.score.validate_ties(ti,vi)
        return
    t=track_at(p.song,ti)
    for vi in range(2):
        last={}
        for m in t.measures:
            for b in m.voices[vi].beats:
                for n in b.notes:
                    if n.type.name=='tie' and last.get(n.string)!=n.value:
                        raise ValueError('Edit both ends of a tie together')
                    last[n.string]=n.value


def register_arrange(mcp,c):
    @mcp.tool("analyze_track")
    def analyze_track(track_index:int=0,source:str|None=None)->dict[str,object]:
        """Describe texture and low-register single notes."""
        frames=Part(c,track_index,source).frames
        return dict(status='success',chords=sum(len(b.notes)>1 for b in frames),
                    melody=sum(len(b.notes)==1 and b.notes[0].midi>=48 for b in frames),
                    bass=sum(len(b.notes)==1 and b.notes[0].midi<48 for b in frames))

    @mcp.tool("arrange_track")
    def arrange_track(action:Action,track_index:int=0,target:int|None=None,start:int=0,
                      count:int|None=None,at:int=0,repeats:int=1,strings:list[int]|None=None,
                      min_midi:int|None=None,beat:int|None=None,voice:int|None=None,
                      source:str|None=None,output_path:str|None=None,
                      donor:str|None=None)->dict[str,object]:
        """Edit session or native GP8 copy. Copy/repeat replace bars at 'at'. Split defaults to highest;
        split_parts extracts single-note lead. Move/delete filter by string, MIDI, beat and voice.
        Merge requires aligned voices. Import a matching legacy track from donor (target = donor index)."""
        p=Part(c,track_index,source)
        s=p.score
        tracks=s.ts if s else p.song.tracks
        count=p.count-start if count is None else count
        if start<0 or count<1 or start+count>p.count:
            raise ValueError('Invalid measure range')
        if target is not None and action!='import_track' and not 0<=target<len(tracks):
            raise ValueError('Invalid target')
        dest=track_index
        if action=='delete_track':
            if len(tracks)==1:
                raise ValueError('Keep at least one track')
            if s:
                idx=sum(len(children(one(t,'Staves'),'Staff')) for t in tracks[:track_index])
                for bar in s.bars:
                    ids=value(bar,'Bars').split()
                    ids.pop(idx)
                    put(bar,'Bars',' '.join(ids))
                one(s.root,'Tracks').removeChild(p.track)
                tracks.pop(track_index)
                put(one(s.root,'MasterTrack'),'Tracks',' '.join(t.getAttribute('id') for t in tracks))
            else:
                tracks.pop(track_index)
                for i,t in enumerate(tracks,1):
                    t.number=i
        elif action=='import_track':
            if s or not donor:
                raise ValueError('Provide a legacy GP3/4/5 donor and session')
            t=track_at(gp.parse(donor),target or 0)
            if len(t.measures)!=p.count or any(m.header.timeSignature!=h.timeSignature
                for m,h in zip(t.measures,p.song.measureHeaders)):
                raise ValueError('Match measure counts and meters first')
            dest=duplicate(p,t)
        elif action in ('copy','repeat'):
            dest=track_index if target is None else target
            copy_bars(p,dest,start,count,at,repeats if action=='repeat' else 1)
        else:
            duplicated=action in ('duplicate','rhythm','split','split_parts')
            if duplicated:
                dest=duplicate(p,p.track)
                if s:
                    copy_bars(p,dest,0,p.count,0,1)
            if action=='move':
                if target is None or target==track_index:
                    raise ValueError('Select a different destination track')
                dest=target
                if (tuning(tracks[dest]) if s else [x.value for x in tracks[dest].strings])!=p.open:
                    raise ValueError('Match tunings first')
            cache={}
            for b in p.frames:
                if action=='duplicate':
                    break
                inside=start<=b.measure<start+count
                if not inside and not duplicated:
                    continue
                selected=[n for n in b.notes if inside and (strings is None or n.string in strings)
                    and (min_midi is None or n.midi>=min_midi) and (beat is None or beat==b.beat)
                    and (voice is None or voice==b.voice)]
                if action=='split_parts' and len(b.notes)!=1:
                    selected=[]
                if action=='split' and strings is None and min_midi is None:
                    selected=sorted(selected,key=lambda n:n.midi)[-1:]
                if action=='monophonic':
                    selected=sorted(selected,key=lambda n:n.midi)[:-1]
                if action=='rhythm':
                    selected=[]
                if action=='merge_voices':
                    if b.voice==0 or not b.notes:
                        continue
                    selected=b.notes
                if action in ('move','merge_voices') and not selected:
                    continue
                if duplicated or action in ('move','merge_voices'):
                    key=(b.measure,0 if action=='merge_voices' else b.voice)
                    if key not in cache:
                        cache[key]=grid(p,dest,*key)
                    beats=cache[key]
                    duration=lambda x: rhythm(s,x) if s else x.duration.time
                    if (b.beat>=len(beats) or duration(beats[b.beat])!=b.length
                        or sum(map(duration,beats[:b.beat]))!=b.start):
                        raise ValueError('Align destination rhythm first')
                    dst=beats[b.beat]
                    combined=[] if duplicated else list(notes(p,dst))
                    combined.extend(n.raw for n in selected)
                    keys=[value(props(n)['String'],'String') if s else n.string for n in combined]
                    if len(set(keys))!=len(keys):
                        raise ValueError('Destination string collision')
                    assign(p,dst,combined)
                if action!='rhythm':
                    assign(p,b.raw,[n.raw for n in b.notes if all(n is not x for x in selected)])
        if action!='delete_track':
            for ti in {dest,track_index}:
                validate(p,ti)
        p.publish(output_path)
        return dict(status='success',track=dest,tracks=len(tracks))
