"""GP5 note editing. All indices zero-based except strings, numbered from high E."""
from copy import deepcopy
from typing import Literal, Annotated
from pydantic import BaseModel, ConfigDict, Field
import guitarpro.models as m
from utils.json_export import encode


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Point(Strict):
    position: int = Field(ge=0, le=12, description='Relative position, 0=start, 12=end')
    semitones: int = Field(ge=-24, le=24)
    vibrato: bool = False


class Curve(Strict):
    kind: Literal['bend','bendRelease','bendReleaseBend','prebend','prebendRelease',
                  'dip','dive','releaseUp','invertedDip','return_','releaseDown']
    points: list[Point] = Field(min_length=2, max_length=32)

    def build(self, bar=False):
        kind = m.BendType[self.kind]
        if (kind.value >= 6) != bar:
            raise ValueError('Use dip through releaseDown for tremolo bar, bend through prebendRelease for string bends')
        if any(a.position > b.position for a,b in zip(self.points,self.points[1:])):
            raise ValueError('Curve positions must be ordered')
        # PyGuitarPro 0.11 writes 25 units per point. GP8 reads 50 per semitone.
        return m.BendEffect(kind, max(abs(p.semitones) for p in self.points)*100,
            [m.BendPoint(p.position,p.semitones*2,p.vibrato) for p in self.points])


class Harmonic(Strict):
    kind: Literal['natural','artificial','tapped','pinch','semi']
    fret: int | None = Field(None, ge=0, le=36)
    pitch: int | None = Field(None, ge=0, le=11)
    octave: Literal['ottava','quindicesima','ottavaBassa','quindicesimaBassa'] = 'ottava'

    def build(self, n):
        if self.kind == 'tapped':
            if self.fret is None:
                raise ValueError('Tapped harmonic needs fret')
            return m.TappedHarmonic(self.fret)
        if self.kind == 'artificial':
            return m.ArtificialHarmonic(m.PitchClass(self.pitch if self.pitch is not None else n.realValue%12),
                                        m.Octave[self.octave])
        return {'natural':m.NaturalHarmonic,'pinch':m.PinchHarmonic,'semi':m.SemiHarmonic}[self.kind]()


class Effects(Strict):
    palm_mute: bool = False
    vibrato: bool = False
    legato: bool = Field(False, description='Hammer-on or pull-off to next note on this string')
    ghost: bool = False
    accent: bool = False
    let_ring: bool = False
    staccato: bool = False
    slides: list[Literal['intoFromAbove','intoFromBelow','shiftSlideTo','legatoSlideTo','outDownwards','outUpwards']] = Field(default_factory=list)
    bend: Curve | None = None
    harmonic: Harmonic | None = None
    tremolo_picking: Literal[8,16,32] | None = None
    trill_fret: int | None = Field(None,ge=0,le=36)
    trill_duration: Literal[16,32,64] = 16
    grace_fret: int | None = Field(None,ge=0,le=36)
    tapping: bool = Field(False,description='Applies to the entire beat')
    slap_pop: Literal["slapping","popping"] | None = None
    tremolo_bar: Curve | None = Field(None,description='Applies to the entire beat')

    def apply(self,n):
        e=n.effect
        e.palmMute,e.vibrato,e.hammer=self.palm_mute,self.vibrato,self.legato
        e.ghostNote,e.accentuatedNote=self.ghost,self.accent
        e.letRing,e.staccato=self.let_ring,self.staccato
        e.slides=[m.SlideType[s] for s in self.slides]
        if self.bend:
            e.bend=self.bend.build()
        if self.harmonic:
            e.harmonic=self.harmonic.build(n)
        if self.tremolo_picking:
            e.tremoloPicking=m.TremoloPickingEffect(m.Duration(self.tremolo_picking))
        if self.trill_fret is not None:
            e.trill=m.TrillEffect(self.trill_fret,m.Duration(self.trill_duration))
        if self.grace_fret is not None:
            e.grace=m.GraceEffect(fret=self.grace_fret)
        if self.slap_pop:
            if self.tapping:
                raise ValueError("Choose one right-hand technique")
            n.beat.effect.slapEffect=m.SlapEffect[self.slap_pop]
        if self.tapping:
            n.beat.effect.slapEffect=m.SlapEffect.tapping
        if self.tremolo_bar:
            n.beat.effect.tremoloBar=self.tremolo_bar.build(True)


class Event(Strict):
    measure_index: int = Field(ge=0)
    beat_index: int = Field(ge=0)
    voice_index: Literal[0,1] = 0
    duration: Literal[1,2,4,8,16,32,64] = 4
    dotted: bool = False
    string: int | None = Field(None,ge=1,le=7)
    fret: int | None = Field(None,ge=0,le=36)
    kind: Literal['normal','dead','rest'] = 'normal'
    effects: Effects | None = None


def track_at(song,index):
    if song is None or not 0 <= index < len(song.tracks):
        raise ValueError('Load a score and select an existing track')
    return song.tracks[index]


def apply_event(t,x,replace):
    if x.measure_index >= len(t.measures):
        raise ValueError('Add the measure first')
    bar=t.measures[x.measure_index]
    v=bar.voices[x.voice_index]
    if x.beat_index > len(v.beats):
        raise ValueError('No gaps allowed. Insert explicit rests')
    dur=m.Duration(x.duration,isDotted=x.dotted)
    if x.beat_index==len(v.beats):
        used=sum(b.duration.time for b in v.beats)
        if used+dur.time > bar.header.length:
            raise ValueError('Measure overflow')
        b=m.Beat(v,duration=dur,start=bar.header.start+used,status=m.BeatStatus.normal)
        v.beats.append(b)
    else:
        b=v.beats[x.beat_index]
        if b.duration.time!=dur.time:
            raise ValueError('Existing beat duration differs')
    if x.kind=='rest':
        if b.notes or x.string is not None or x.fret is not None or x.effects:
            raise ValueError('Rest requires an empty beat without string, fret or effects')
        b.status=m.BeatStatus.rest
        return
    if x.string is None or x.string>len(t.strings) or x.fret is None or x.fret>t.fretCount:
        raise ValueError('Invalid string or fret for track')
    old=next((n for n in b.notes if n.string==x.string),None)
    if old and not replace:
        raise ValueError('String already occupied. Use replace=True to overwrite that note')
    if old:
        b.notes.remove(old)
    b.status=m.BeatStatus.normal
    n=m.Note(b,string=x.string,value=x.fret,type=m.NoteType[x.kind])
    if x.effects:
        x.effects.apply(n)
    b.notes.append(n)


def batch(controller,index,events,replace=False):
    if not events:
        raise ValueError('No events supplied')
    track_at(controller.current_song,index)
    song=deepcopy(controller.current_song)
    for i,event in enumerate(events):
        try:
            apply_event(song.tracks[index],event,replace)
        except Exception as exc:
            raise ValueError(f'Event {i}: {exc}') from exc
    controller.current_song=song
    return {'status':'success','count':len(events)}


def register(mcp,controller):
    @mcp.tool()
    def add_gp_notes(track_index:int, events:list[Event], replace:bool=False) -> dict:
        """Atomic ordered batch. Zero-based measures/beats, 1-based strings. Same beat makes a chord. replace overwrites a note on the same string, retaining beat effects."""
        return batch(controller,track_index,events,replace)

    @mcp.tool()
    def set_gp_tuning(track_index:int, pitches:list[Annotated[int,Field(ge=0,le=127)]]) -> dict:
        """MIDI pitches high string first, e.g. [64,59,55,50,45,40]. Frets retained."""
        t=track_at(controller.current_song,track_index)
        if not 1<=len(pitches)<=7 or t.isPercussionTrack:
            raise ValueError('Expected 1 to 7 strings on a pitched track')
        if any(n.string>len(pitches) for bar in t.measures for v in bar.voices for b in v.beats for n in b.notes):
            raise ValueError('A removed string has notes')
        t.strings=[m.GuitarString(i,p) for i,p in enumerate(pitches,1)]
        return {'status':'success','tuning':pitches}
