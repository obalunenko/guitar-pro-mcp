"""Import file formats into the existing GP8 or legacy editing pipelines."""
from pathlib import Path
from types import SimpleNamespace
from arrange import duplicate
from fractions import Fraction
import subprocess
import mido
import guitarpro.models as g
from gp8 import Score
from project_io import staged
from fretboard import Hit


def convert(source,output):
    if Path(source).suffix.lower() not in ('.gp','.gpx','.gp3','.gp4','.gp5') or Path(output).suffix.lower()!='.gp':
        raise ValueError('Expected Guitar Pro source and a new .gp destination')
    if Path(source).stat().st_size>128*1024**2:
        raise ValueError('Source too large')
    with staged(output) as tmp:
        with tmp.open('xb') as stream:
            subprocess.run(['node',str(Path(__file__).with_name('gp_backend')/'convert.mjs'),
                            str(Path(source).resolve())],stdout=stream,check=True,timeout=60)
        score=Score(tmp)
        return dict(status='success',tracks=len(score.ts),measures=len(score.bars),
                    warning='Notation conversion only. Check RSE, audio, layouts and articulations.')


def midi_part(path,track_index,tuning):
    return midi_tracks(path, [track_index], [tuning])


def midi_tracks(path, indices, tunings):
    if not 1 <= len(indices) <= 16 or len(set(indices)) != len(indices):
        raise ValueError("Select 1..16 distinct tracks")
    if len(indices) != len(tunings) or any(not 1 <= len(t) <= 7 or
            any(not 0 <= pitch <= 127 for pitch in t) for t in tunings):
        raise ValueError("Supply one valid legacy tuning per selected track")
    midi = mido.MidiFile(path)
    if midi.type==2 or midi.ticks_per_beat<=0 or any(not 0<=i<len(midi.tracks) for i in indices):
        raise ValueError('Select a synchronous MIDI track')
    tempos = {0: 120}
    meters = {0: (4, 4)}
    tick = 0
    for msg in mido.merge_tracks(midi.tracks):
        tick += msg.time
        pos = round(Fraction(tick * 4, midi.ticks_per_beat))
        if msg.type == 'set_tempo':
            tempos[pos] = round(mido.tempo2bpm(msg.tempo))
        if msg.type == 'time_signature':
            if not 1 <= msg.numerator <= 32 or msg.denominator not in (1, 2, 4, 8, 16):
                raise ValueError('Unsupported MIDI meter')
            meters[pos] = (msg.numerator, msg.denominator)
    parts = [events_for(midi, i) for i in indices]
    end = max(event[1] for part in parts for event in part)
    container = SimpleNamespace(song=None, score=None)
    for index, pitches, events in zip(indices, tunings, parts):
        track = midi.tracks[index]
        part = build_part(track, pitches, events, end, tempos, meters)
        if container.song is None:
            container.song = part
        else:
            ti = duplicate(container, part.tracks[0])
            container.song.tracks[ti].name = part.tracks[0].name
    return container.song


def events_for(midi, track_index):
    active={}
    events=[]
    tick=0
    for msg in midi.tracks[track_index]:
        tick+=msg.time
        if msg.type not in ('note_on','note_off') or msg.channel==9:
            continue
        pos=round(Fraction(tick*4,midi.ticks_per_beat))
        key=(msg.channel,msg.note)
        if msg.type=='note_on' and msg.velocity:
            if key in active:
                raise ValueError('Overlapping MIDI retrigger')
            active[key]=(pos,msg.velocity)
        elif key in active:
            start,velocity=active.pop(key)
            events.append((start,max(pos,start+1),msg.note,velocity))
    if active or not events or len(events)>20000:
        raise ValueError('Expect 1..20000 complete pitched MIDI notes')
    return events


def build_part(track, tuning, events, end, tempos, meters):
    song = g.Song(tempo=tempos[0])
    t = song.tracks[0]
    t.strings = [g.GuitarString(i, x) for i,x in enumerate(tuning,1)]
    t.name = track.name or 'MIDI guitar'
    t.channel.instrument = next((msg.program for msg in track
                                 if msg.type == 'program_change' and msg.channel != 9), 25)
    if end>16384:
        raise ValueError('Maximum 1024 measures')
    from fretboard import candidates
    starts = {}
    size = 0
    meter = meters[0]
    while size < end:
        if len(starts) >= 1024:
            raise ValueError('Maximum 1024 measures')
        meter = meters.get(size, meter)
        starts[size] = meter
        size += meter[0] * 16 // meter[1]
    if any(pos not in starts for pos in meters if pos < end):
        raise ValueError('MIDI meter change inside a measure')
    slots=[[] for _ in range(size)]
    # Equal pitches, velocities and quantized onsets can be independent attacks.
    for event_id, (start,stop,note,velocity) in enumerate(sorted(events)):
        for j in range(start,stop):
            slots[j].append((start,note,velocity,event_id))
            if len(slots[j])>len(tuning):
                raise ValueError('More simultaneous notes than strings')
    last={}
    for j,slot in enumerate(slots):
        if j and j in starts:
            song.newMeasure()
            h=song.measureHeaders[-1]
            h.number=len(song.measureHeaders)
            h.start=song.measureHeaders[-2].end
        if j in starts:
            num, den = starts[j]
            song.measureHeaders[-1].timeSignature = g.TimeSignature(num, g.Duration(den))
        v=t.measures[-1].voices[0]
        b=g.Beat(v,start=960+j*240,duration=g.Duration(16),
                 status=g.BeatStatus.normal if slot else g.BeatStatus.rest)
        if j and j in tempos:
            b.effect.mixTableChange = g.MixTableChange(tempo=g.MixTableItem(tempos[j]), hideTempo=False)
        v.beats.append(b)
        ns=[]
        for key in slot:
            st,f=last.get(key,(0,0))
            ns.append(Hit(st,f,key[1],locked=key[0]<j))
        shapes=candidates(ns,tuning,t.fretCount,'lowest_fret')
        if not shapes:
            raise ValueError(f'No available fingering at sixteenth {j}')
        last=dict(zip(slot,shapes[0][1]))
        for (start,note,velocity,_),(st,fret) in last.items():
            b.notes.append(g.Note(b,value=fret,string=st,velocity=velocity,
                type=g.NoteType.tie if start<j else g.NoteType.normal))
    return song


def register_formats(mcp,c):
    @mcp.tool()
    def convert_to_gp8(file_path:str,output_path:str)->dict:
        """Convert GP6 .gpx, GP7 .gp or legacy scores via alphaTab. Does not preserve all playback data."""
        return convert(file_path,output_path)

    @mcp.tool()
    def import_midi(file_path:str,track_index:int=0,tuning_high_first:list[int]|None=None,
                    track_indices:list[int]|None=None, tunings_high_first:list[list[int]]|None=None)->dict[str,object]:
        """Load selected pitched tracks in order, padded to a common timeline. Sixteenth grid, 1..7 strings per track."""
        ids = [track_index] if track_indices is None else track_indices
        if tunings_high_first is not None and tuning_high_first is not None:
            raise ValueError("Choose one shared tuning or per-track tunings")
        pitches = [64,59,55,50,45,40] if tuning_high_first is None else tuning_high_first
        tunings = [pitches] * len(ids) if tunings_high_first is None else tunings_high_first
        song = midi_tracks(file_path, ids, tunings)
        c.current_song = song
        return dict(status='success',tempo=song.tempo,measures=len(song.measureHeaders),
                    tracks=len(song.tracks),track_indices=ids)
