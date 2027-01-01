"""Native GP8 RSE operations. All public indexes are zero based."""
from pathlib import Path
from typing import Annotated, Literal
from pydantic import Field
from editor import Strict
from gp8 import add, value
from gp8_project import put
from project_io import staged, write_project
from rse import CHAIN, Unit, children, one, read, set_text, text, tracks

# GP8 DSP parameter numbers in ascending order. Numeric GPIF keys stay valid.
CONTROL_NAMES = {
    "A01_ComboTop30": "bass treble top_cut volume time level speed depth",
    "A02_ComboAmericanClean": "bass middle treble volume reverb speed intensity",
    "A03_ComboAmericanTweed": "bass middle treble presence volume",
    "A04_ComboEddie": "channel gain low mid high presence volume",
    "A05_StackBritishVintage": "gain bass middle treble volume",
    "A06_StackBritishStack": "channel gain bass middle treble presence volume reverb",
    "A07_StackRecti": "channel gain bass mid treble presence master",
    "A08_StackModern": "channel gain bass middle treble presence volume",
    "A09_StackOverloud": "channel gain bass middle treble presence volume",
    "A10_StackClassic": "gain ultra_lo ultra_hi bass midrange frequency treble master",
    "A11_StackAural": "gain bass treble gain_1 freq_1 gain_2 freq_2 gain_3 freq_3 gain_4 freq_4 aural_enhancer master",
    "A12_SpeakerRotary": "rotor_speed tube_gain room rotor_balance bass_rotor_slow_speed bass_rotor_fast_speed treble_rotor_slow_speed treble_rotor_fast_speed bass_rotor_acceleration bass_rotor_deceleration treble_rotor_acceleration treble_deceleration level",
    "A15_LightBassLight": "gain bass mid treble presence volume",
    "E01_OverdriveBlues": "gain tone level",
    "E02_OverdrivePreamp": "gain tone level",
    "E03_OverdriveScreamer": "overdrive tone level",
    "E04_OverdriveJordan": "attack tone level",
    "E05_OverdriveBOverdrive": "drive low mid hi level",
    "E06_DistortionRat": "distortion filter volume",
    "E07_DistortionGrunge": "grunge low loud high",
    "E08_DistortionDistoPlus": "disto tone level",
    "E09_DistortionClassic": "dist tone level",
    "E10_DistortionMetal": "dist tone level",
    "E12_FuzzFast": "fuzz tone volume",
    "E13_FuzzPi": "sustain tone volume",
    "E14_FuzzBender": "attack tone volume",
    "E15_ChorusEnsemble": "rate depth level",
    "E16_ChorusString": "depth level",
    "E17_ChorusBChorus": "rate depth level",
    "E18_FlangerMistress": "rate color range",
    "E19_FlangerJet": "harmonics manual range speed enhance",
    "E20_Phaser90": "speed depth level",
    "E21_PhaserStone": "rate depth level",
    "E22_VibratoVibe": "rate depth level",
    "E23_TremoloOpto": "speed intensity",
    "E24_TremoloBias": "speed intensity",
    "E25_ReverbSpring": "rev_time level",
    "E26_CompressorOrange": "sustain level",
    "E27_CompressorSorr": "sustain level",
    "E28_PitchOctaver": "oct_1 oct_2 direct_level",
    "E29_PitchWham": "pitch_coarse pitch_fine mix",
    "E30_EqGEq": "hz_100 hz_200 hz_400 hz_800 hz_1600 hz_3200 hz_6400 level",
    "E31_EqBEq": "hz_50 hz_120 hz_400 hz_500 hz_800 hz_4500 hz_10000 level",
    "E33_WahAutoWah": "depth manual mode",
    "E35_WahBWah": "filter depth",
    "E36_WahJimi": "filter",
    "E37_WahBaby": "filter",
    "E38_WahHorse": "filter",
    "E39_WahVintage": "filter",
    "M01_StudioReverbHallConcertHall": "dry wet time size colour predelay",
    "M02_StudioReverbHallSmallTheater": "dry wet time size colour",
    "M03_StudioReverbRoomStudioA": "dry wet time colour decay",
    "M04_StudioReverbRoomAmbience": "dry wet time colour decay",
    "M05_StudioReverbPlatePercussive": "dry wet time colour decay",
    "M06_DynamicAnalogDynamic": "gate_threshold gate_ratio compressor_threshold compressor_ratio attack release gain limiter_threshold",
    "M07_DynamicClassicDynamic": "gain ratio level",
    "M08_GraphicEQ10Band": "global_range low_cut_filter input_gain hz_32 hz_63 hz_125 hz_250 hz_500 hz_1000 hz_2000 hz_4000 hz_8000 hz_16000",
    "M11_DelayTapeDelay": "d_time regen tape level",
    "M12_DelayDigitalDelay": "d_time regen level",
    "M13_ModulationDigitalChorus": "speed depth colour level",
    "M14_ModulationDigitalFlanger": "speed depth resonance level",
}
CONTROLS = {key: names.split() for key, names in CONTROL_NAMES.items()}
COUNTS = {key: len(names) for key, names in CONTROLS.items()}
CHANNELS = {
    "A04_ComboEddie": {"clean": 0, "lead": 1},
    "A06_StackBritishStack": {"a": 0, "b": 1},
    "A07_StackRecti": {"clean": 0, "lead": 1},
    "A08_StackModern": {"clean": 0, "crunch": 0.5, "lead": 1},
    "A09_StackOverloud": {"clean": 0, "dist": 1},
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
    position: float = Field(0, ge=0, lt=1, allow_inf_nan=False)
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


def describe_effect(node):
    effect = parse_effect(node)
    names = CONTROLS.get(effect.id, [])
    controls = dict(zip(names, effect.parameters)) if len(names) == len(effect.parameters) else {}
    return dict(effect.model_dump(), controls=controls)


def patch_controls(effect_id, values, changes):
    names = CONTROLS.get(effect_id, [])
    result = list(values)
    edited = set()
    for key, number in changes.items():
        if key.isdecimal() and str(int(key)) == key:
            index = int(key)
        else:
            if len(names) != len(values):
                raise ValueError('Unknown parameter layout. Use a numeric index')
            name = key.lower().strip().replace(' ', '_').replace('-', '_')
            if effect_id in AMPLIFIERS:
                for aliases in [('middle','mid','midrange'), ('bass','low'), ('treble','high')]:
                    if name in aliases:
                        name = next((alias for alias in aliases if alias in names), name)
            if effect_id == 'M12_DelayDigitalDelay':
                name = {'time':'d_time', 'feedback':'regen', 'mix':'level'}.get(name, name)
            if name not in names:
                raise ValueError(f'Unknown control {key} for {effect_id}. Use {names}')
            index = names.index(name)
            if name == 'channel' and number not in CHANNELS[effect_id].values():
                raise ValueError(f'Expected channel value in {CHANNELS[effect_id]}')
        if index >= len(values) or index in edited:
            raise ValueError(f'Invalid or repeated parameter {key}')
        edited.add(index)
        result[index] = str(number)
    return result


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


def library_effects(paths):
    """Index donor layouts by ID and arity. Keep one XML prototype for each."""
    if not paths:
        return {}
    if len(paths)>12:
        raise ValueError('Select up to twelve GP8 libraries')
    models = {}
    for path in paths:
        source = read(path)
        for group in source.getElementsByTagName('EffectChain'):
            for item in items(group):
                if not item.getAttribute('id') or not children(item,'Parameters'):
                    continue
                key = (item.getAttribute('id'),len(value(item,'Parameters').split()))
                if key not in models:
                    models[key] = (path,item.cloneNode(True))
    return models


def build(doc, effect, models=None):
    layout = (effect.id,len(effect.parameters))
    if models and layout in models:
        node = doc.importNode(models[layout][1],True)
        put(node,'Parameters',numbers(effect.parameters))
        toggle(node,effect.bypass)
        return node
    sizes = catalog(doc).get(effect.id)
    if not sizes or len(effect.parameters) not in sizes:
        raise ValueError(f'Unknown effect or incorrect parameter count for {effect.id}. See list_gp8_effects')
    node = doc.createElement('Effect')
    node.setAttribute('id', effect.id)
    add(node, 'Parameters', numbers(effect.parameters))
    toggle(node, effect.bypass)
    return node


def replace(doc, chain, effects, donor_paths=None):
    models = library_effects(donor_paths)
    nodes = [build(doc, effect, models) for effect in effects]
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


def amp_start(model):
    """Editable starting values, not factory patches."""
    if model == STACK:
        return list(map(float, dict(CHAIN)[STACK].split()))
    return [0.0 if key in ('channel', 'reverb', 'speed', 'depth', 'intensity', 'ultra_lo', 'ultra_hi')
            else 0.35 if key in ('gain', 'volume', 'master') else 0.5 for key in CONTROLS[model]]


def register_engine(mcp):
    @mcp.tool()
    def list_gp8_effects(file_path: str | None = None, donor_paths:list[str]|None=None,
                         query:str='') -> dict:
        """Search IDs and control names across the built-ins, the current project and up to twelve GP8 libraries."""
        counts = catalog(read(file_path) if file_path else None)
        sources = {}
        for (key,size),(path,item) in library_effects(donor_paths).items():
            counts.setdefault(key,set()).add(size)
            sources.setdefault(key,[]).append(dict(path=path,count=size,
                parameters=value(item,'Parameters').split()))
        terms = query.casefold().split()
        return ok([dict(id=k, counts=sorted(v), amp=k in AMPLIFIERS,
                        builtin=k in COUNTS, libraries=sources.get(k,[]),
                        controls={name:i for i,name in enumerate(CONTROLS.get(k, []))},
                        channels=CHANNELS.get(k, {}),
                        starting_parameters=amp_start(k) if k in AMPLIFIERS else None)
                   for k,v in sorted(counts.items())
                   if all(term in (k+' '+CONTROL_NAMES.get(k,'')).casefold() for term in terms)])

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
                       effects=[describe_effect(e) if e.getAttribute('id') else None
                                for e in items(chain)]))

    @mcp.tool()
    def set_gp8_effect_chain(file_path: str, output_path: str, effects: list[Effect],
                             track_index: Index = 0, sound_index: Index = 0,
                             donor_paths:list[str]|None=None) -> dict:
        """Use donor_paths for additional models. Replace the entire chain in a new GP8. Supply 0..6 effects in signal order. Empty clears it."""
        doc, _, _, chain = select(file_path, track_index, sound_index)
        replace(doc, chain, effects, donor_paths)
        return save(doc, file_path, output_path)

    @mcp.tool()
    def set_gp8_effect_parameters(file_path: str, output_path: str, effect_index: Index,
                                  parameters: dict[str,Unit] | None = None, bypass: bool | None = None,
                                  track_index: Index = 0, sound_index: Index = 0) -> dict:
        """Patch named controls (gain, bass, middle, treble, etc.) or numeric indexes with normalized 0..1 values. See list_gp8_effects."""
        doc, _, _, chain = select(file_path, track_index, sound_index)
        e = at(items(chain), effect_index, 'effect')
        if not parameters and bypass is None:
            raise ValueError('Supply parameters or bypass')
        vals = value(e,'Parameters').split()
        if not vals:
            raise ValueError('Empty effect slot')
        if parameters:
            vals = patch_controls(e.getAttribute('id'), vals, parameters)
            put(e,'Parameters',' '.join(vals))
        if bypass is not None:
            toggle(e,bypass)
        return save(doc, file_path, output_path)

    @mcp.tool()
    def set_gp8_amp(file_path: str, output_path: str, amp_id: str | None = None,
                    parameters: list[Unit] | None = None, track_index: Index = 0,
                    sound_index: Index = 0, effect_index: Index | None = None,
                    controls: dict[str,Unit] | None = None) -> dict:
        """Patch named controls on the current amp, e.g. controls={"gain":0.8,"middle":0.6}. Omit amp_id to keep the model. Omit the array to use model starting values."""
        doc, _, _, chain = select(file_path, track_index, sound_index)
        amps = [e for e in items(chain) if e.getAttribute('id') in AMPLIFIERS]
        if effect_index is not None:
            old = at(items(chain), effect_index, 'effect')
            if old not in amps:
                raise ValueError('Selected slot is not an amplifier')
        elif len(amps)>1:
            raise ValueError('Specify effect_index for multiple amplifiers')
        else:
            old = amps[0] if amps else None
        if controls == {}:
            raise ValueError('Supply at least one control')
        current = old.getAttribute('id') if old is not None else None
        if amp_id is None:
            if controls and not current:
                raise ValueError('No existing amplifier. Specify amp_id to add one')
            amp_id = current if controls else STACK
        if amp_id not in AMPLIFIERS:
            raise ValueError('Choose an amp from list_gp8_effects')
        if controls and parameters is None and current == amp_id:
            vals = value(old, 'Parameters').split()
            put(old, 'Parameters', ' '.join(patch_controls(amp_id, vals, controls)))
            return save(doc, file_path, output_path)
        if parameters is None:
            parameters = amp_start(amp_id)
        if controls:
            parameters = patch_controls(amp_id, parameters, controls)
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
                        new_sound_name: str | None = None, donor_paths:list[str]|None=None) -> dict:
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
        replace(doc,chain,preset.effects,donor_paths)
        return dict(save(doc,file_path,output_path),sound_index=index)

    @mcp.tool()
    def copy_gp8_sound(file_path: str, donor_path: str, output_path: str, name: str,
                       track_index: Index = 0, donor_track: Index = 0, donor_sound: Index = 0) -> dict:
        """Append an entire native RSE sound including its soundbank, pickup settings and effect XML."""
        doc = read(file_path)
        track = at(tracks(doc), track_index, 'track')
        _, source, sound, _ = select(donor_path, donor_track, donor_sound)
        name = name.strip()
        if not name or ';' in name or any(value(s, 'Name') == name for s in sounds(track)):
            raise ValueError('Choose a unique sound name without semicolons')
        if value(one(source, 'InstrumentSet'), 'Type') != value(one(track, 'InstrumentSet'), 'Type'):
            raise ValueError('Use matching instrument types')
        if sound.getElementsByTagName('AssetId'):
            raise ValueError('Cannot transfer external assets')
        copy = doc.importNode(sound, True)
        cdata(copy, 'Name', name)
        cdata(copy, 'Label', name)
        put(copy, 'Role', 'User')
        sound_key(copy)
        index = len(sounds(track))
        one(track, 'Sounds').appendChild(copy)
        return dict(save(doc, file_path, output_path), sound_index=index)

    @mcp.tool()
    def set_gp8_sound_automation(file_path: str, output_path: str, changes: list[Switch],
                                 track_index: Index = 0) -> dict:
        """Switch sounds at a bar and optional fractional position in [0,1). Preserve other automation events. Use zero-based indexes."""
        doc = read(file_path)
        track = at(tracks(doc),track_index,'track')
        bars = children(one(doc.documentElement,'MasterBars'),'MasterBar')
        group = one(track,'Automations') if children(track,'Automations') else add(track,'Automations')
        if not changes or len({(x.bar,x.position) for x in changes})!=len(changes):
            raise ValueError('Supply one change per position')
        if value(track,'ForcedSound','-1')!='-1':
            raise ValueError('Disable forced sound before automating this track')
        for change in sorted(changes,key=lambda x:(x.bar,x.position)):
            at(bars,change.bar,'bar')
            sound = at(sounds(track),change.sound_index,'sound')
            key = sound_key(sound)
            pos = (change.bar,change.position)
            for a in children(group,'Automation'):
                if (value(a,'Type')=='Sound' and int(value(a,'Bar','0'))==change.bar
                        and float(value(a,'Position','0'))==change.position):
                    group.removeChild(a)
            event = add(group,'Automation')
            for tag,v in [('Type','Sound'),('Linear','false'),('Bar',change.bar),
                          ('Position',change.position or 0),('Visible','true')]:
                add(event,tag,v)
            cdata(event,'Value',key)
            for a in children(group,'Automation'):
                if (int(value(a,'Bar','0')),float(value(a,'Position','0')))>pos:
                    group.insertBefore(event,a)
                    break
        return save(doc,file_path,output_path)

    @mcp.tool()
    def import_gp8_effects(file_path:str, donor_paths:list[str],output_path:str|None=None,
                           track_index:Index=0,sound_index:Index=0,
                           selection:list[int]|None=None)->dict:
        """Discover additional effects from GP8 sound libraries. Optionally append selected slots including original XML."""
        doc,_,_,chain=select(file_path,track_index,sound_index)
        rows=[]
        slots=[]
        if not 1<=len(donor_paths)<=12:
            raise ValueError('Supply one to twelve GP8 files')
        for path in donor_paths:
            source=read(path)
            for group in source.getElementsByTagName('EffectChain'):
                for effect in items(group):
                    if effect.getAttribute('id') and children(effect,'Parameters'):
                        rows.append(dict(index=len(slots),source=path,**describe_effect(effect)))
                        slots.append(doc.importNode(effect,True))
        if selection is not None:
            if not output_path or not selection or len(items(chain))+len(selection)>6:
                raise ValueError('Choose effects fitting the six slots and a new output path')
            for i in selection:
                chain.appendChild(at(slots,i,'donor slot').cloneNode(True))
            save(doc,file_path,output_path)
        return ok(rows)
