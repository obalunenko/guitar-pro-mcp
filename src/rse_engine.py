"""Native GP8 RSE operations. All public indexes are zero based."""
from pathlib import Path
from typing import Annotated, Literal
from pydantic import Field
from editor import Strict
from gp8 import add, value
from gp8_project import put
from project_io import staged, write_project
from rse import CHAIN, Unit, children, one, read, set_text, text, tracks

# GPIF Effect IDs with a consistent number of normalized Parameters.
COUNTS = {
    "A01_ComboTop30": 8,
    "A02_ComboAmericanClean": 7,
    "A03_ComboAmericanTweed": 5,
    "A04_ComboEddie": 7,
    "A05_StackBritishVintage": 5,
    "A06_StackBritishStack": 8,
    "A07_StackRecti": 7,
    "A08_StackModern": 7,
    "A09_StackOverloud": 7,
    "A10_StackClassic": 8,
    "A11_StackAural": 13,
    "A12_SpeakerRotary": 13,
    "A15_LightBassLight": 6,
    "E01_OverdriveBlues": 3,
    "E02_OverdrivePreamp": 3,
    "E03_OverdriveScreamer": 3,
    "E04_OverdriveJordan": 3,
    "E05_OverdriveBOverdrive": 5,
    "E06_DistortionRat": 3,
    "E07_DistortionGrunge": 4,
    "E08_DistortionDistoPlus": 3,
    "E09_DistortionClassic": 3,
    "E10_DistortionMetal": 3,
    "E12_FuzzFast": 3,
    "E13_FuzzPi": 3,
    "E14_FuzzBender": 3,
    "E15_ChorusEnsemble": 3,
    "E16_ChorusString": 2,
    "E17_ChorusBChorus": 3,
    "E18_FlangerMistress": 3,
    "E19_FlangerJet": 5,
    "E20_Phaser90": 3,
    "E21_PhaserStone": 3,
    "E22_VibratoVibe": 3,
    "E23_TremoloOpto": 2,
    "E24_TremoloBias": 2,
    "E25_ReverbSpring": 2,
    "E26_CompressorOrange": 2,
    "E27_CompressorSorr": 2,
    "E28_PitchOctaver": 3,
    "E29_PitchWham": 3,
    "E30_EqGEq": 8,
    "E31_EqBEq": 8,
    "E33_WahAutoWah": 3,
    "E35_WahBWah": 2,
    "E36_WahJimi": 1,
    "E37_WahBaby": 1,
    "E38_WahHorse": 1,
    "E39_WahVintage": 1,
    "M01_StudioReverbHallConcertHall": 6,
    "M02_StudioReverbHallSmallTheater": 5,
    "M03_StudioReverbRoomStudioA": 5,
    "M04_StudioReverbRoomAmbience": 5,
    "M05_StudioReverbPlatePercussive": 5,
    "M06_DynamicAnalogDynamic": 8,
    "M07_DynamicClassicDynamic": 3,
    "M08_GraphicEQ10Band": 13,
    "M11_DelayTapeDelay": 4,
    "M12_DelayDigitalDelay": 3,
    "M13_ModulationDigitalChorus": 4,
    "M14_ModulationDigitalFlanger": 4
}

Index = Annotated[int, Field(ge=0)]
STACK = 'A06_StackBritishStack'
AMPLIFIERS = {key for key in COUNTS if key.startswith('A') and key != 'A12_SpeakerRotary'}


class Effect(Strict):
    id: str = Field(pattern=r'^[A-Za-z0-9_]+$', max_length=128)
    parameters: list[Unit] = Field(min_length=1, max_length=128)
    bypass: bool = False


class Preset(Strict):
    format: Literal['gp8-chain-1']
    effects: list[Effect] = Field(max_length=6)


class Switch(Strict):
    bar: Index
    sound_index: Index


def at(items, index, kind):
    if not 0 <= index < len(items):
        raise ValueError(f'Invalid {kind} index {index}')
    return items[index]


def sounds(track):
    return children(one(track, 'Sounds'), 'Sound')


def chain_of(sound):
    return one(one(sound, 'RSE'), 'EffectChain')


def items(chain):
    return children(chain, 'Effect')


def parse_effect(node):
    return Effect(id=node.getAttribute('id'),
                  parameters=text(one(node, 'Parameters')).split(),
                  bypass=bool(children(node, 'Bypass') or children(node, 'ByPass')))


def catalog(doc=None):
    result = {key: {count} for key, count in COUNTS.items()}
    if doc is not None:
        for track in tracks(doc):
            for group in track.getElementsByTagName('EffectChain'):
                for effect in items(group):
                    key = effect.getAttribute('id')
                    if key and children(effect, 'Parameters'):
                        result.setdefault(key, set()).add(len(value(effect, 'Parameters').split()))
    return result


def toggle(node, bypass):
    for tag in ('Bypass', 'ByPass'):
        for flag in children(node, tag):
            node.removeChild(flag)
    if bypass:
        node.insertBefore(node.ownerDocument.createElement('Bypass'), one(node, 'Parameters'))


def numbers(raw):
    return ' '.join(str(float(x)) for x in raw)


def build(doc, effect):
    sizes = catalog(doc).get(effect.id)
    if not sizes or len(effect.parameters) not in sizes:
        raise ValueError(f'Unknown effect or incorrect parameter count for {effect.id}. See list_gp8_effects')
    node = doc.createElement('Effect')
    node.setAttribute('id', effect.id)
    add(node, 'Parameters', numbers(effect.parameters))
    toggle(node, effect.bypass)
    return node


def replace(doc, chain, effects):
    nodes = [build(doc, effect) for effect in effects]
    if len(nodes) > 6:
        raise ValueError('Maximum six effect slots')
    for old in items(chain):
        chain.removeChild(old)
    for node in nodes:
        chain.appendChild(node)


def select(path, ti, si):
    doc = read(path)
    track = at(tracks(doc), ti, 'track')
    sound = at(sounds(track), si, 'sound')
    return doc, track, sound, chain_of(sound)


def save(doc, src, dst):
    if Path(dst).suffix.lower() != '.gp':
        raise ValueError('Use a new .gp path')

    def verify(path):
        if read(path).documentElement.toxml() != doc.documentElement.toxml():
            raise ValueError('RSE verification failed')

    write_project(src, dst, doc, verify)
    return dict(status='success', path=str(dst))


def ok(data):
    return dict(status='success', data=data)


def get_strip(track):
    strip = one(one(track, 'RSE'), 'ChannelStrip')
    if strip.getAttribute('version') != 'E56':
        raise ValueError('Expected an E56 mixer strip')
    params = value(strip, 'Parameters').split()
    if len(params) != 16:
        raise ValueError('Unexpected E56 mixer layout')
    return strip, params


def cdata(parent, tag, data):
    # GP8 reads these labels and automation identifiers specifically as CDATA.
    if ']]>' in data:
        raise ValueError('Invalid CDATA terminator in sound name')
    node = one(parent, tag) if children(parent, tag) else add(parent, tag)
    while node.firstChild:
        node.removeChild(node.firstChild)
    node.appendChild(parent.ownerDocument.createCDATASection(data))


def sound_key(sound):
    parts = [value(sound, key) for key in ('Path','Name','Role')]
    if any(not part or ';' in part for part in parts):
        raise ValueError('Expected an unambiguous sound path, name and role')
    return ';'.join(parts)


def register_engine(mcp):
    @mcp.tool()
    def list_gp8_effects(file_path: str | None = None) -> dict:
        """Return known RSE IDs and parameter counts, plus effects found in an optional GP8."""
        counts = catalog(read(file_path) if file_path else None)
        return ok([dict(id=k, counts=sorted(v), amp=k in AMPLIFIERS)
                   for k,v in sorted(counts.items())])

    @mcp.tool()
    def get_gp8_effect_chain(file_path: str, track_index: Index = 0, sound_index: Index = 0) -> dict:
        """Read the selected sound, its effect slots, initial mixer values and sound events."""
        _, track, sound, chain = select(file_path, track_index, sound_index)
        mixer = dict(state=value(track, 'PlaybackState', 'Default'))
        if children(track,'RSE') and children(one(track,'RSE'),'ChannelStrip'):
            try:
                _, params = get_strip(track)
                mixer.update(volume=float(params[12]), pan=float(params[11]))
            except ValueError as error:
                mixer['warning'] = str(error)
        events = [dict(bar=int(value(a,'Bar','0')), position=float(value(a,'Position','0')),
                       sound=value(a,'Value')) for group in children(track,'Automations')
                  for a in children(group,'Automation') if value(a,'Type')=='Sound']
        return ok(dict(name=value(sound,'Name'), mixer=mixer, automation=events,
                       effects=[parse_effect(e).model_dump() if e.getAttribute('id') else None
                                for e in items(chain)]))

    @mcp.tool()
    def set_gp8_effect_chain(file_path: str, output_path: str, effects: list[Effect],
                             track_index: Index = 0, sound_index: Index = 0) -> dict:
        """Replace the entire chain in a new GP8. Supply 0..6 effects in signal order. Empty clears it."""
        doc, _, _, chain = select(file_path, track_index, sound_index)
        replace(doc, chain, effects)
        return save(doc, file_path, output_path)

    @mcp.tool()
    def set_gp8_effect_parameters(file_path: str, output_path: str, effect_index: Index,
                                  parameters: dict[str,Unit] | None = None, bypass: bool | None = None,
                                  track_index: Index = 0, sound_index: Index = 0) -> dict:
        """Patch a slot using decimal zero-based parameter keys and normalized 0..1 values."""
        doc, _, _, chain = select(file_path, track_index, sound_index)
        e = at(items(chain), effect_index, 'effect')
        if not parameters and bypass is None:
            raise ValueError('Supply parameters or bypass')
        vals = value(e,'Parameters').split()
        if not vals:
            raise ValueError('Empty effect slot')
        for key, v in (parameters or {}).items():
            if not key.isdecimal() or str(int(key))!=key or int(key)>=len(vals):
                raise ValueError(f'Invalid parameter {key}')
            vals[int(key)] = str(v)
        if parameters:
            put(e,'Parameters',' '.join(vals))
        if bypass is not None:
            toggle(e,bypass)
        return save(doc, file_path, output_path)

    @mcp.tool()
    def set_gp8_amp(file_path: str, output_path: str, amp_id: str = STACK,
                    parameters: list[Unit] | None = None, track_index: Index = 0,
                    sound_index: Index = 0, effect_index: Index | None = None) -> dict:
        """Replace an amplifier in place, or append one if absent. New non-Stack models need full values."""
        doc, _, _, chain = select(file_path, track_index, sound_index)
        if amp_id not in AMPLIFIERS:
            raise ValueError('Choose an amp from list_gp8_effects')
        amps = [e for e in items(chain) if e.getAttribute('id') in AMPLIFIERS]
        if effect_index is not None:
            old = at(items(chain), effect_index, 'effect')
            if old not in amps:
                raise ValueError('Selected slot is not an amplifier')
        elif len(amps)>1:
            raise ValueError('Specify effect_index for multiple amplifiers')
        else:
            old = amps[0] if amps else None
        if parameters is None:
            if amp_id != STACK:
                raise ValueError('Supply all amplifier parameters')
            parameters = dict(CHAIN)[STACK].split()
        node = build(doc, Effect(id=amp_id,parameters=parameters))
        if old is not None:
            chain.replaceChild(node,old)
        elif len(items(chain))<6:
            chain.appendChild(node)
        else:
            raise ValueError('No free amplifier slot')
        return save(doc, file_path, output_path)

    @mcp.tool()
    def set_gp8_mixer(file_path: str, output_path: str, track_index: Index = 0,
                      volume: Unit | None = None, pan: Unit | None = None,
                      state: Literal['Default','Mute','Solo'] | None = None) -> dict:
        """Set initial E56 volume and pan (0 left, .5 center, 1 right) and playback state. Keep later automation."""
        doc = read(file_path)
        track = at(tracks(doc),track_index,'track')
        if volume is None and pan is None and state is None:
            raise ValueError('Supply volume, pan or state')
        if state is not None:
            put(track,'PlaybackState',state)
        if volume is not None or pan is not None:
            strip, vals = get_strip(track)
            for index, v in ((11,pan),(12,volume)):
                if v is None:
                    continue
                vals[index] = str(v)
                for a in strip.getElementsByTagName('Automation'):
                    if (value(a,'Type')==f'DSPParam_{index}' and int(value(a,'Bar','0'))==0
                            and float(value(a,'Position','0'))==0):
                        put(a,'Value',v)
            put(strip,'Parameters',' '.join(vals))
        return save(doc,file_path,output_path)

    @mcp.tool()
    def save_gp8_preset(file_path: str, preset_path: str, track_index: Index = 0,
                        sound_index: Index = 0) -> dict:
        """Export effect order, parameters and bypass states to a new gp8-chain-1 JSON file."""
        _, _, _, chain = select(file_path,track_index,sound_index)
        if Path(preset_path).suffix.lower()!='.json':
            raise ValueError('Expected .json output')
        preset = Preset(format='gp8-chain-1',effects=[parse_effect(e) for e in items(chain)
                                                    if e.getAttribute('id')])
        with staged(preset_path) as temp:
            temp.write_text(preset.model_dump_json(indent=2)+'\n',encoding='utf-8')
            if Preset.model_validate_json(temp.read_bytes()) != preset:
                raise ValueError('Preset verification failed')
        return dict(status='success',path=preset_path)

    @mcp.tool()
    def load_gp8_preset(file_path: str, output_path: str, preset_path: str,
                        track_index: Index = 0, sound_index: Index = 0,
                        new_sound_name: str | None = None) -> dict:
        """Load a chain into a sound. Provide new_sound_name to add a separate switchable copy."""
        path = Path(preset_path)
        if path.suffix.lower()!='.json' or path.stat().st_size>65536:
            raise ValueError('Expected a preset JSON up to 64 KiB')
        preset = Preset.model_validate_json(path.read_bytes())
        doc, track, sound, chain = select(file_path,track_index,sound_index)
        index = sound_index
        if new_sound_name is not None:
            name = new_sound_name.strip()
            if not name or ';' in name or any(value(s,'Name')==name for s in sounds(track)):
                raise ValueError('Choose a unique sound name without semicolons')
            sound = sound.cloneNode(True)
            cdata(sound,'Name',name)
            cdata(sound,'Label',name)
            put(sound,'Role','User')
            sound_key(sound)
            index = len(sounds(track))
            one(track,'Sounds').appendChild(sound)
            chain = chain_of(sound)
        replace(doc,chain,preset.effects)
        return dict(save(doc,file_path,output_path),sound_index=index)

    @mcp.tool()
    def set_gp8_sound_automation(file_path: str, output_path: str, changes: list[Switch],
                                 track_index: Index = 0) -> dict:
        """Switch existing sounds at bar starts. Preserve other automation events. Use zero-based indexes."""
        doc = read(file_path)
        track = at(tracks(doc),track_index,'track')
        bars = children(one(doc.documentElement,'MasterBars'),'MasterBar')
        group = one(track,'Automations') if children(track,'Automations') else add(track,'Automations')
        if not changes or len({x.bar for x in changes})!=len(changes):
            raise ValueError('Supply one change per selected bar')
        if value(track,'ForcedSound','-1')!='-1':
            raise ValueError('Disable forced sound before automating this track')
        for change in sorted(changes,key=lambda x:x.bar):
            at(bars,change.bar,'bar')
            sound = at(sounds(track),change.sound_index,'sound')
            key = sound_key(sound)
            pos = (change.bar,0)
            for a in children(group,'Automation'):
                if (value(a,'Type')=='Sound' and int(value(a,'Bar','0'))==change.bar
                        and float(value(a,'Position','0'))==0):
                    group.removeChild(a)
            event = add(group,'Automation')
            for tag,v in [('Type','Sound'),('Linear','false'),('Bar',change.bar),
                          ('Position',0),('Visible','true')]:
                add(event,tag,v)
            cdata(event,'Value',key)
            for a in children(group,'Automation'):
                if (int(value(a,'Bar','0')),float(value(a,'Position','0')))>pos:
                    group.insertBefore(event,a)
                    break
        return save(doc,file_path,output_path)
