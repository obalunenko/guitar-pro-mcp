"""Copy-on-write edits for native projects."""
from fractions import Fraction
from typing import Literal
from gp8 import Score, add, value, one, children, props, tuning, VALUES
from gp8_project import put, clone_track, empty_bar
from project_io import audio_features
from positions import rhythm
from rse_engine import get_strip
from editor import Strict
from pydantic import Field


def group(node, name):
    return one(node,name) if children(node,name) else add(node,name)


def check(s):
    for i,t in enumerate(s.ts):
        try:
            tuning(t)
        except ValueError:
            continue
        for vi in range(4):
            s.validate_ties(i,vi)


def splice(s,index,count,delete):
    size=len(s.bars)
    if not 0<=index<=size or not 1<=count<=512 or (delete and (index+count>size or count==size)):
        raise ValueError('Invalid range or last remaining bar')
    if audio_features(s.path,s.doc):
        raise ValueError('Detach synchronized audio before changing the timeline')
    for a in list(s.root.getElementsByTagName('Automation')):
        pos=int(value(a,'Bar','0'))
        if pos==0 and float(value(a,'Position','0'))==0:
            continue
        if delete and index<=pos<index+count:
            a.parentNode.removeChild(a)
        elif pos>=index:
            put(a,'Bar',pos+(-count if delete else count))
    if delete:
        for h in s.bars[index:index+count]:
            s.master.removeChild(h)
        del s.bars[index:index+count]
    else:
        ref=s.bars[max(0,index-1)]
        for j in range(count):
            h=s.doc.createElement('MasterBar')
            for tag in ('Key','Time','TripletFeel'):
                for x in children(ref,tag):
                    h.appendChild(x.cloneNode(True))
            add(h,'Bars',' '.join(empty_bar(s,value(s.table['Bar'][idx],'Clef','G2'))
                                   for idx in value(ref,'Bars').split()))
            s.master.insertBefore(h,s.bars[index+j] if index<size else None)
            s.bars.insert(index+j,h)
    check(s)


def import_track(s,donor,ti):
    d=Score(donor)
    if not 0<=ti<len(d.ts) or [value(x,'Time') for x in d.bars]!=[value(x,'Time') for x in s.bars]:
        raise ValueError('Select a donor track with matching bars and meters')
    tuning(d.ts[ti])
    # The two archives have independent IDs, even for shared voices and rhythms.
    cache={}
    def transfer(kind,key):
        if key=='-1':
            return key
        if (kind,key) in cache:
            return cache[kind,key]
        n,idx=s.new(kind,s.doc.importNode(d.table[kind][key],True))
        cache[kind,key]=idx
        for tag,sub in {'Bar':[('Voices','Voice')],'Voice':[('Beats','Beat')],
                        'Beat':[('Notes','Note')]}.get(kind,[]):
            if children(n,tag):
                put(n,tag,' '.join(transfer(sub,k) for k in value(n,tag).split()))
        if kind=='Beat':
            r=one(n,'Rhythm')
            r.setAttribute('ref',transfer('Rhythm',r.getAttribute('ref')))
        return idx
    clone_track(s,s.doc.importNode(d.ts[ti],True))
    for mi,h in enumerate(s.bars):
        ids=value(h,'Bars').split()
        ids[-1]=transfer('Bar',d.bar(ti,mi).getAttribute('id'))
        put(h,'Bars',' '.join(ids))
    check(s)


def durations(ticks):
    if ticks % 60:
        for num, den in ((3,2),(5,4),(7,4),(9,8),(11,8),(13,8)):
            scaled = ticks * Fraction(num, den)
            if not scaled % 60:
                for k, _, _ in durations(scaled):
                    yield k, num, den
                return
        raise ValueError('Cannot express merged subdivision with supported tuplets')
    while ticks:
        for k in VALUES:
            if Fraction(3840,k)<=ticks:
                yield k, 1, 1
                ticks-=Fraction(3840,k)
                break
        else:
            raise ValueError('Merge requires rhythms on the 1/64 grid')


def merge(s,ti,mi):
    bar=s.bar(ti,mi,True)
    events=[]
    edges={0,3840*Fraction(value(s.bars[mi],'Time'))}
    for vid in value(bar,'Voices').split():
        if vid=='-1':
            continue
        t=0
        for bid in value(s.table['Voice'][vid],'Beats').split():
            b=s.table['Beat'][bid]
            end=t+rhythm(s,b)
            if end==t or end>3840*Fraction(value(s.bars[mi],'Time')):
                raise ValueError('Grace or overfull measure')
            edges.add(end)
            events.append((t,end,b))
            t=end
    if not events:
        return
    v,vid=s.new('Voice')
    put(bar,'Voices',' '.join([vid]+['-1']*(len(value(bar,'Voices').split())-1)))
    bids=[]
    points=sorted(edges)
    for left,right in zip(points,points[1:]):
        at=left
        for k, num, den in durations(right-left):
            end=at+Fraction(3840*den,k*num)
            active=[e for e in events if e[0]<=at<e[1] and value(e[2],'Notes')]
            starts=[b for start,_,b in active if start==at]
            if len(starts)>1 and any(children(b,'Whammy') or props(b) for b in starts):
                raise ValueError('Conflicting beat effects need manual review')
            b,bid=s.new('Beat',starts[0] if starts else None)
            bids.append(bid)
            if not starts:
                add(b,'Dynamic','F')
                add(b,'Properties')
            r,rid=s.new('Rhythm')
            add(r,'NoteValue',VALUES[k])
            if num != den:
                add(r, 'PrimaryTuplet', num=num, den=den)
            group(b,'Rhythm').setAttribute('ref',rid)
            ids=[]
            strings=set()
            for start,stop,src in active:
                for key in value(src,'Notes').split():
                    n,nid=s.new('Note',s.table['Note'][key])
                    st=value(props(n)['String'],'String')
                    if st in strings:
                        raise ValueError('Overlapping notes on the same string')
                    strings.add(st)
                    if start<at or end<stop:
                        if any(x in props(n) for x in ('Bended','Slide','HopoOrigin')) or children(n,'Trill'):
                            raise ValueError('Cannot subdivide this articulation safely')
                        tie=group(n,'Tie')
                        for name,flag in [('origin',end<stop),('destination',start<at)]:
                            tie.setAttribute(name,'true' if flag or tie.getAttribute(name)=='true' else 'false')
                    ids.append(nid)
            if ids:
                put(b,'Notes',' '.join(ids))
            at=end
    add(v,'Beats',' '.join(bids))


class Point(Strict):
    bar:int=Field(ge=0)
    position:float=Field(0,ge=0,lt=1)
    volume:float|None=Field(None,ge=0,le=1)
    pan:float|None=Field(None,ge=0,le=1)
    tempo:int|None=Field(None,ge=20,le=400)
    linear:bool=False


def automate(s,ti,points):
    if not 0<=ti<len(s.ts) or not points:
        raise ValueError('Select a track and provide automation')
    for x in points:
        if x.bar>=len(s.bars) or all(v is None for v in (x.pan,x.volume,x.tempo)):
            raise ValueError('Invalid automation point')
        for kind,val in [('Tempo',x.tempo),('DSPParam_11',x.pan),('DSPParam_12',x.volume)]:
            if val is None:
                continue
            if kind=='Tempo':
                if audio_features(s.path,s.doc):
                    raise ValueError('Review synchronized audio before changing tempo')
                parent=one(s.root,'MasterTrack')
                val=f'{val} 2'
            else:
                parent,params=get_strip(s.ts[ti])
                if not x.bar and not x.position:
                    params[int(kind[-2:])]=str(val)
                    put(parent,'Parameters',' '.join(params))
            autos=group(parent,'Automations')
            key=(x.bar,x.position)
            for node in children(autos,'Automation'):
                if value(node,'Type')==kind and (int(value(node,'Bar','0')),float(value(node,'Position','0')))==key:
                    autos.removeChild(node)
            a=add(autos,'Automation')
            for tag,data in [('Type',kind),('Linear',str(x.linear).lower()),('Bar',x.bar),
                             ('Position',x.position),('Visible','true'),('Value',val)]:
                add(a,tag,data)
            for other in children(autos,'Automation'):
                if (int(value(other,'Bar','0')),float(value(other,'Position','0')))>key:
                    autos.insertBefore(a,other)
                    break


def register_score_ops(mcp):
    @mcp.tool()
    def edit_gp8_timeline(file_path:str,output_path:str,action:Literal['insert','delete','merge_voices','import_track'],
                          index:int=0,count:int=1,track_index:int=0,donor:str|None=None)->dict:
        """Insert empty bars before index, delete bars, merge differently timed voices, or append donor track_index."""
        s=Score(file_path)
        if action=='import_track':
            if not donor:
                raise ValueError('Missing donor .gp')
            import_track(s,donor,track_index)
        elif action=='merge_voices':
            if not 0<=index<index+count<=len(s.bars):
                raise ValueError('Invalid range')
            for mi in range(index,index+count):
                merge(s,track_index,mi)
            check(s)
        else:
            splice(s,index,count,action=='delete')
        return s.save(output_path)

    @mcp.tool()
    def automate_gp8_mix(file_path:str,output_path:str,points:list[Point],track_index:int=0)->dict:
        """Tempo, E56 pan and volume automation. Position is the fraction of the bar."""
        s=Score(file_path)
        automate(s,track_index,points)
        return s.save(output_path)
