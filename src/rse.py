"""Read GP8 track sounds and write a new GP8 copy. GP5 editing remains independent."""
from pathlib import Path
from xml.dom import minidom
from zipfile import ZipFile
from project_io import write_project
from typing import Annotated, Literal
from pydantic import Field

SCORE = 'Content/score.gpif'
DELAY = 'M12_DelayDigitalDelay'
CHAIN = [('E03_OverdriveScreamer','0.85 0 0.67'),
         ('A06_StackBritishStack','1 0.91 0.67 0.32 0.69 0.51 0.95 0'),
         ('E30_EqGEq','0.171717 0.474747 0.474747 0.474747 0.474747 0.474747 0.474747 0.222222')]
Unit = Annotated[float,Field(ge=0,le=1,allow_inf_nan=False)]


def read(path):
    with ZipFile(path) as z:
        if len(z.namelist()) != len(set(z.namelist())) or sum(f.file_size for f in z.infolist())>128*1024**2:
            raise ValueError('Duplicate entries or project above 128 MiB')
        data=z.read(SCORE)
        if b'<!ENTITY' in data.upper() or b'<!DOCTYPE' in data.upper() or b'\0' in data:
            raise ValueError('Expected UTF-8 GPIF without DTD')
        doc=minidom.parseString(data)
        if not text(one(doc.documentElement,'GPVersion')).startswith('8.'):
            raise ValueError('Use a native Guitar Pro 8 .gp project')
        return doc


def children(parent,tag):
    return [n for n in parent.childNodes if getattr(n,'tagName',None)==tag]


def one(parent,tag):
    nodes=children(parent,tag)
    if len(nodes)!=1:
        raise ValueError('Expected a single '+tag)
    return nodes[0]


def text(node):
    return ''.join(n.data for n in node.childNodes if n.nodeType in (3,4))


def set_text(node,value):
    while node.firstChild:
        node.removeChild(node.firstChild)
    if node.tagName in {'Title','SubTitle','Artist','Album','Music','Words','WordsAndMusic',
                         'Copyright','Tabber','Notices','Instructions','Name','ShortName',
                         'OriginalFilePath','EmbeddedFilePath','OriginalFileSha1','Text','Label'}:
        if ']]>' in value:
            raise ValueError('Invalid CDATA terminator')
        node.appendChild(node.ownerDocument.createCDATASection(value))
    else:
        node.appendChild(node.ownerDocument.createTextNode(value))


def tracks(doc):
    return children(one(doc.documentElement,'Tracks'),'Track')


def inspect(doc):
    rows=[]
    for i,t in enumerate(tracks(doc)):
        for j,s in enumerate(t.getElementsByTagName('Sound')):
            effects=[dict(id=e.getAttribute('id'),parameters=text(one(e,'Parameters')))
                     for chain in s.getElementsByTagName('EffectChain') for e in children(chain,'Effect')]
            rows.append(dict(track_index=i,sound_index=j,track=text(one(t,'Name')),
                             name=text(one(s,'Name')),effects=effects))
    return rows


def register_rse(mcp):
    @mcp.tool()
    def get_gp8_sounds(file_path:str)->dict:
        """Read GP8 RSE sound names, ordered effect IDs and raw parameters from disk."""
        return dict(status='success',data=inspect(read(file_path)))

    @mcp.tool()
    def set_gp8_guitar_sound(file_path:str,output_path:str,track_index:int=0,sound_index:int=0,
                             preset:Literal['distortion','keep']='distortion',
                             delay:bool=True,time:Unit=0.5,feedback:Unit=0.4,mix:Unit=0.5)->dict:
        """Create a new .gp copy. Use GP8 electric guitar tracks. Distortion replaces the chain with Screamer, British Stack, G-EQ. keep retains other effects. Digital delay controls are normalized 0..1, not milliseconds. Does not modify an open window."""
        dst=Path(output_path)
        if dst.suffix.lower()!='.gp' or dst.exists():
            raise ValueError('Choose an unused .gp filename')
        doc=read(file_path)
        if track_index<0 or sound_index<0:
            raise ValueError('Indices start at zero')
        t=tracks(doc)[track_index]
        if text(one(one(t,'InstrumentSet'),'Type'))!='electricGuitar':
            raise ValueError('Select an electric guitar track')
        s=t.getElementsByTagName('Sound')[sound_index]
        rse=one(s,'RSE')
        chain=one(rse,'EffectChain')
        if preset=='distortion':
            set_text(one(rse,'SoundbankPatch'),'Classic-Guitar')
            set_text(one(one(s,'MIDI'),'Program'),'30')
        for e in children(chain,'Effect'):
            if preset=='distortion' or e.getAttribute('id')==DELAY:
                chain.removeChild(e)
        items=list(CHAIN) if preset=='distortion' else []
        if delay:
            items.append((DELAY,f'{time:g} {feedback:g} {mix:g}'))
        if len(children(chain,'Effect'))+len(items)>6:
            raise ValueError('No available pedal slot')
        for code,params in items:
            effect=doc.createElement('Effect')
            effect.setAttribute('id',code)
            p=doc.createElement('Parameters')
            set_text(p,params)
            effect.appendChild(p)
            chain.appendChild(effect)
        def verify(path):
            result = inspect(read(path))
            if result != inspect(doc):
                raise ValueError("RSE verification failed")
            return result
        result = write_project(file_path, dst, doc, verify)
        return dict(status='success',data=result)
