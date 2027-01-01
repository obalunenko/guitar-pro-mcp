"""Editable, versioned JSON for PyGuitarPro 0.11. No dynamic imports or pickle."""
import json
from enum import Enum
from pathlib import Path
import attrs
import guitarpro.models as m

MODELS = {c.__name__: c for c in vars(m).values()
          if isinstance(c, type) and c.__module__ == m.__name__ and attrs.has(c)}
ENUMS = {c.__name__: c for c in vars(m).values()
         if isinstance(c, type) and c.__module__ == m.__name__ and issubclass(c, Enum)}
PARENTS = {m.Track:'song', m.Measure:'track', m.Voice:'measure', m.Beat:'voice', m.Note:'beat'}
FORMAT = 'gp-score-1'


def encode(x):
    if isinstance(x, Enum):
        return {'$enum': type(x).__name__, 'value': x.value}
    if isinstance(x, (list, tuple)):
        return [encode(v) for v in x]
    if attrs.has(type(x)):
        skip = {PARENTS.get(type(x)), '_currentRepeatGroup'}
        if isinstance(x, m.Measure):
            skip.add('header')
        return {'$type': type(x).__name__, **{
            f.name: encode(getattr(x, f.name)) for f in attrs.fields(type(x))
            if f.init and f.name not in skip}}
    return x


def decode(x):
    if isinstance(x, list):
        return [decode(v) for v in x]
    if not isinstance(x, dict):
        return x
    if '$enum' in x:
        v = x['value']
        return ENUMS[x['$enum']](tuple(v) if isinstance(v, list) else v)
    cls = MODELS[x['$type']]
    fields = {f.name: f.alias for f in attrs.fields(cls) if f.init}
    args = {fields[k]: decode(v) for k,v in x.items() if k != '$type'}
    if cls in PARENTS:
        args[PARENTS[cls]] = None
    if cls is m.Measure:
        args['header'] = None
    if cls is m.Song and args.get('versionTuple'):
        args['versionTuple'] = tuple(args['versionTuple'])
    return cls(**args)


def song_to_json(song):
    return {'format': FORMAT, 'song': encode(song)}


def json_to_song(data, gp=None):
    if data.get('format') != FORMAT:
        raise ValueError('Expected gp-score-1 JSON')
    song = decode(data['song'])
    if not isinstance(song, m.Song) or not song.tracks or not song.measureHeaders:
        raise ValueError('Empty or invalid score')
    headers, song.measureHeaders = song.measureHeaders, []
    for header in headers:
        song.addMeasureHeader(header)
    for t in song.tracks:
        t.song = song
        if len(t.measures) != len(headers) or not 1 <= len(t.strings) <= 7:
            raise ValueError('Invalid track dimensions')
        for bar,h in zip(t.measures,headers):
            bar.track, bar.header = t,h
            if len(bar.voices) != 2:
                raise ValueError('Expected two GP5 voices')
            for voice in bar.voices:
                voice.measure = bar
                for beat in voice.beats:
                    beat.voice = voice
                    for n in beat.notes:
                        n.beat = beat
                        if not 1 <= n.string <= len(t.strings):
                            raise ValueError('Invalid string')
    return song


def export_to_json(song, file_path):
    data = json.dumps(song_to_json(song), ensure_ascii=False, indent=2, allow_nan=False)
    Path(file_path).write_text(data, encoding='utf-8')
    return True


def import_from_json(file_path, gp=None):
    return json_to_song(json.loads(Path(file_path).read_text(encoding='utf-8')))
