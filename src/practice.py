"""Practice annotations and reversible exercises on existing guitar parts."""
from pathlib import Path
from typing import Literal
from shutil import copyfile
from difflib import unified_diff
import json
import guitarpro as gp
from guitarpro import models as g
from gp8 import prop, children, value, one, Score, tuning, partial_capo
from gp8_project import put
from positions import Part
from fretboard import issues, finger_groups
from arrange import assign, validate
from project_io import staged


def practice(p,start,count,max_span,tempo,simplify,mark):
    if not 0<=start<start+count<=p.count:
        raise ValueError('Invalid range')
    frames=[b for b in p.frames if start<=b.measure<start+count]
    warnings=issues(frames,len(p.open),max_span,7)
    plan=[]
    previous={}
    slurs={}
    attacks={}
    highest_rate=0
    moves=0
    stretches=0
    for b in frames:
        if not b.notes:
            slurs.pop(b.voice,None)
            continue
        chord=sorted(b.notes,key=lambda n:n.midi,reverse=True)
        selected=chord[:1] if simplify else chord
        if simplify:
            assign(p,b.raw,[n.raw for n in selected])
        active=[n.fret for n in selected if n.fret]
        low,high=min(active,default=0),max(active,default=0)
        pos=previous.get(b.voice,low)
        if low:
            new=max(1,high-3,min(pos,low))
            moves+=abs(new-pos)
            previous[b.voice]=new
            pos=new
            stretches=max(stretches,high-low)
        connected = slurs.get(b.voice,set())
        attack = any(not n.tied and n.string not in connected for n in selected)
        slurs[b.voice] = {n.string for n in selected if n.legato}
        direction=None
        if attack:
            direction=('Down','Up')[attacks.get(b.voice,0)%2]
            attacks[b.voice]=attacks.get(b.voice,0)+1
            highest_rate=max(highest_rate,tempo*16/float(b.length or 60))
            if mark:
                if p.score:
                    if not children(b.raw,'Properties'):
                        from gp8 import add
                        add(b.raw,'Properties')
                    prop(b.raw,'PickStroke','Direction',direction)
                else:
                    b.raw.effect.pickStroke=g.BeatStrokeDirection[direction.lower()]
        fingers=[]
        groups = finger_groups([(n.string,n.fret) for n in selected])
        assignment = {st:i for i,group in enumerate(groups,1) for st in group}
        for n in selected:
            f = n.fret-pos+1 if n.fret else 0
            if len(selected)>1 and n.fret:
                f = assignment[n.string] if high-low <= max_span else None
            if f is None or not 0<=f<=4 or (n.fret and not f):
                f=None
            fingers.append(dict(string=n.string,fret=n.fret,finger=f))
            if mark and f and not n.tied:
                if p.score:
                    put(n.raw,'LeftFingering',' IMAC'[f])
                else:
                    n.raw.effect.leftHandFinger=g.Fingering(f)
        plan.append(dict(measure=b.measure,voice=b.voice,beat=b.beat,pick=direction,
                         position=pos,fingers=fingers,barres=[g for g in groups if len(g)>1]))
    score=min(100,round(5*highest_rate+5*stretches+20*moves/max(1,len(plan))+3*len(warnings)))
    return dict(status='success',difficulty=score,peak_attacks_per_second=round(highest_rate,2),
                shifts_in_frets=moves,span=stretches,issues=warnings,plan=plan)


def version_data(path, index):
    from hashlib import sha256
    from zipfile import ZipFile
    from gp8_project import project_info
    from utils.json_export import encode
    if Path(path).suffix.lower() != '.gp':
        song = gp.parse(str(path))
        if not 0 <= index < len(song.tracks):
            raise ValueError('Unknown track')
        track = song.tracks[index]
        return dict(metadata=[song.title,song.artist,song.album,song.tempo],
                    tracks=[t.name for t in song.tracks], tuning=[[s.value for s in track.strings],track.offset],
                    sound=[encode(track.channel),encode(track.rse)],
                    bars=[encode(h) for h in song.measureHeaders],
                    beats=[encode(m) for m in track.measures])
    score = Score(path)
    if not 0 <= index < len(score.ts):
        raise ValueError('Unknown track')
    track = score.ts[index]
    info = project_info(score)
    data = score.describe(index,0,len(score.bars))
    def xml(parent, *tags):
        return [n.toxml() for tag in tags for n in children(parent,tag)]
    with ZipFile(path) as archive:
        assets = [(name,sha256(archive.read(name)).hexdigest()) for name in sorted(archive.namelist())
                  if name.startswith('Content/Assets/')]
    return dict(metadata=[info['metadata']],tracks=info['tracks'],bars=info['bars'],
                tempos=info['tempos'],beats=data['beats'],
                tuning=[data['tuning'],data['partial_capo'],xml(track,'Staves')],
                sound=xml(track,'RSE','Sounds','AudioEngineState','Automations','PlaybackState'),
                backing=xml(score.root,'BackingTrack','Assets') + assets +
                [a.toxml() for a in one(score.root,'MasterTrack').getElementsByTagName('Automation')
                 if value(a,'Type')=='SyncPoint'])


def register_practice(mcp,c):
    @mcp.tool()
    def practice_track(track_index:int=0,source:str|None=None,start:int=0,count:int|None=None,
                       tempo:int=120,max_span:int=5,action:Literal['analyze','annotate','simplify','exercise']='analyze',
                       repeats:int=2,output_path:str|None=None)->dict:
        """Estimate difficulty at practice BPM. Annotate alternate picking/fingers, keep top notes or loop selected bars in a new exercise."""
        if not 20<=tempo<=400 or not 1<=max_span<=24:
            raise ValueError('Invalid tempo or reach')
        p=Part(c,track_index,source)
        count=p.count-start if count is None else count
        result=practice(p,start,count,max_span,tempo,action=='simplify',action=='annotate')
        if action=='exercise':
            if not 1<=repeats<=32 or count*repeats>512:
                raise ValueError('Invalid repeat count')
            if p.score:
                from score_ops import splice, automate, Point
                s=p.score
                if start+count<p.count:
                    splice(s,start+count,p.count-start-count,True)
                if start:
                    splice(s,0,start,True)
                for _ in range(repeats-1):
                    for h in s.bars[:count]:
                        s.bars.append(s.master.appendChild(h.cloneNode(True)))
                for a in list(s.root.getElementsByTagName('Automation')):
                    if value(a,'Type')=='Tempo':
                        a.parentNode.removeChild(a)
                automate(s,track_index,[Point(bar=0,tempo=tempo)])
            else:
                from copy import deepcopy
                song=p.song
                headers=song.measureHeaders[start:start+count]
                originals=[t.measures[start:start+count] for t in song.tracks]
                song.measureHeaders=[]
                for t in song.tracks:
                    t.measures=[]
                song.tempo=tempo
                for j in range(count*repeats):
                    h=deepcopy(headers[j%count])
                    h.start=song.measureHeaders[-1].end if j else 960
                    h.number=j+1
                    song.measureHeaders.append(h)
                    for t,ms in zip(song.tracks,originals):
                        old=ms[j%count]
                        m=deepcopy(old,{id(old.track):t,id(old.header):h})
                        for v in m.voices:
                            for b in v.beats:
                                b.start=h.start+b.start-old.header.start
                        t.measures.append(m)
        if action!='analyze':
            validate(p,track_index)
            p.publish(output_path)
        return result

    @mcp.tool()
    def set_capo(fret:int,track_index:int=0,source:str|None=None,output_path:str|None=None,
                 strings:list[int]|None=None)->dict:
        """Set a full capo, or a partial GP8 capo on strings (1=highest). Use strings=[] and fret=0 to clear only the partial capo."""
        if strings is not None:
            if not source or not output_path:
                raise ValueError('Partial capo requires a native GP8 source and a new output')
            score = Score(source)
            if not 0 <= track_index < len(score.ts):
                raise ValueError('Invalid track')
            track = score.ts[track_index]
            size = len(tuning(track))
            if (not 0 <= fret <= 24 or bool(fret) != bool(strings) or len(strings) != len(set(strings))
                    or any(not 1 <= st <= size for st in strings)):
                raise ValueError('Use distinct strings and a positive fret, or [] and zero')
            staff = one(one(track, 'Staves'), 'Staff')
            prop(staff, 'PartialCapoFret', 'Fret', fret)
            prop(staff, 'PartialCapoStringFlags', 'Bitset',
                 ''.join('1' if i in strings else '0' for i in range(1, size + 1)))
            return dict(score.save(output_path), partial_capo=partial_capo(track))
        p=Part(c,track_index,source)
        if not 0<=fret<=min(12,p.limit):
            raise ValueError('Invalid capo')
        old=p.capo
        p.capo=fret
        if p.score:
            prop(p.staff,'CapoFret','Fret',fret)
        else:
            p.track.offset=fret
        return p.keep_fingering([x+old-fret for x in p.open],True,output_path)

    @mcp.tool()
    def score_versions(action:Literal['compare','undo','redo','checkpoint'],file_path:str,
                       other_path:str|None=None,output_path:str|None=None,track_index:int=0)->dict:
        """Compare project metadata, sounds, timing and the selected track. Undo/redo into new files using local snapshots when originals are missing."""
        if action=='compare':
            if not other_path:
                raise ValueError('Supply both versions')
            left, right = version_data(file_path,track_index), version_data(other_path,track_index)
            changes = [k for k in sorted(left.keys() | right.keys()) if left.get(k) != right.get(k)]
            def lines(data):
                return [f'{k}: {json.dumps(item,sort_keys=True,ensure_ascii=False)}'
                        for k in changes for item in data.get(k,[])]
            return dict(status='success',changed=changes,
                        diff=list(unified_diff(lines(left),lines(right),lineterm='')))
        from history import remember, restore
        if action in ('undo','redo') and not other_path:
            return restore(file_path,output_path,action)
        path=Path(file_path if action=='checkpoint' else other_path or '')
        if not output_path or path.suffix.lower() not in ('.gp','.gp3','.gp4','.gp5') or path.suffix!=Path(output_path).suffix:
            raise ValueError('Use matching score extensions and a new destination')
        if path.suffix.lower()=='.gp':
            from gp8 import Score
            Score(path)
        else:
            gp.parse(str(path))
        with staged(output_path) as temp:
            copyfile(path,temp)
        remember(path,output_path)
        return dict(status='success',path=output_path)
