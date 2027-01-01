"""Pitch-preserving position search, independent of score formats."""
from dataclasses import dataclass, field
from fractions import Fraction
from heapq import nsmallest
from itertools import islice
from typing import Literal

Strategy = Literal["lowest_fret", "highest_string", "lowest_string",
                   "stay_in_position", "phrase_aware"]


@dataclass
class Hit:
    string: int
    fret: int
    midi: int
    raw: object = field(default=None, repr=False)
    tied: bool = False
    locked: bool = False
    legato: bool = False

    def data(self):
        return dict(string=self.string, fret=self.fret, midi=self.midi, tied=self.tied, legato=self.legato)


@dataclass
class Frame:
    measure: int
    voice: int
    beat: int
    start: Fraction
    length: Fraction
    notes: list[Hit]
    raw: object = field(default=None, repr=False)

    def data(self):
        return dict(measure=self.measure, voice=self.voice, beat=self.beat,
                    tick=float(self.start), ticks=float(self.length),
                    notes=[n.data() for n in self.notes])


def bounds(shape):
    frets = [f for _, f in shape if f]
    return min(frets, default=0), max(frets, default=0)


def finger_groups(shape):
    """Group notes that a single barre can cover without muting lower notes."""
    groups = []
    for fret in sorted({f for _,f in shape if f}):
        previous = None
        for string in sorted(s for s,f in shape if f == fret):
            if previous is None or any(previous < s < string and f < fret for s,f in shape):
                groups.append([])
            groups[-1].append(string)
            previous = string
    return groups


def issues(frames, strings, span, jump):
    result = []
    previous = None
    active = []
    for b in sorted(frames, key=lambda b: (b.measure, b.start, b.voice)):
        active = [a for a in active if a.measure == b.measure and a.start+a.length > b.start]
        if not b.notes:
            continue
        active.append(b)
        shape = [(n.string, n.fret) for a in active for n in a.notes]
        lo, hi = bounds(shape)
        checks = dict(over_capacity=len(shape)>strings,
                      collision=len(set(s for s, _ in shape)) < len(shape),
                      stretch=hi-lo>span, jump=bool(lo and previous and abs(previous-lo)>jump),
                      multiple_voices=len(active)>1, fingers_required=len(finger_groups(shape))>4)
        for kind, bad in checks.items():
            if bad:
                result.append(dict(kind=kind, measure=b.measure, voice=b.voice, beat=b.beat))
        if lo:
            previous = lo
    return result


def candidates(notes, tuning, limit, strategy):
    def assign(prefix):
        if len(prefix)==len(notes):
            yield prefix
            return
        n=notes[len(prefix)]
        for st,base in enumerate(tuning,1):
            if n.locked and (st,n.midi-base)!=(n.string,n.fret):
                continue
            if st not in prefix and 0<=n.midi-base<=limit:
                yield from assign(prefix+(st,))

    def possible():
        if len(notes)>len(tuning) or len(tuning)>12:
            return
        for strings in islice(assign(()),4096):
            shape = tuple((s, n.midi-tuning[s-1]) for n,s in zip(notes,strings))
            if any(f<0 or f>limit or (n.locked and (s,f)!=(n.string,n.fret))
                   for n,(s,f) in zip(notes,shape)):
                continue
            lo, hi = bounds(shape)
            cost = 4*(hi-lo) + 12*max(0,hi-lo-4)
            if len(shape)>1 and strategy in ('phrase_aware','stay_in_position'):
                groups = finger_groups(shape)
                cost += 30*max(0,len(groups)-4) + sum(len(group)>1 for group in groups)
            cost += {"lowest_fret":sum(f for s,f in shape),
                     "highest_string":sum(strings), "lowest_string":-sum(strings)
                     }.get(strategy, hi*.1)
            yield cost,shape
    return nsmallest(24,possible())


def solve(frames, tuning, limit, strategy):
    """Bounded dynamic program over chord shapes with tie constraints."""
    if len({b.voice for b in frames if b.notes}) > 1:
        raise ValueError("Merge voices first to avoid cross-voice collisions")
    layers = []
    prev = None
    rest = True
    for b in frames:
        if not b.notes:
            rest = True
            continue
        reset = prev is None or (strategy=="phrase_aware" and
            (rest or b.measure!=prev.measure or abs(b.notes[0].midi-prev.notes[0].midi)>=9))
        links = [(j,i) for j,origin in enumerate(prev.notes) if origin.legato
                 for i,target in enumerate(b.notes) if origin.string == target.string] if prev and not rest else []
        layer = {}
        for cost,shape in candidates(b.notes,tuning,limit,strategy):
            options = []
            for old,(score,_) in (layers[-1] if layers else {(): (0,None)}).items():
                if any(n.tied and (prev is None or rest or not any(
                    p.string==n.string and pos==shape[i] for p,pos in zip(prev.notes,old)))
                    for i,n in enumerate(b.notes)):
                    continue
                if links and any(old[j][0] != shape[i][0] for j,i in links):
                    continue
                a,c = bounds(old)[0],bounds(shape)[0]
                move = abs(a-c) if a and c and not reset else 0
                options.append((score+cost+move*(2 if strategy in
                    ("stay_in_position","phrase_aware") else .1),old))
            if options:
                layer[shape] = min(options)
        if not layer:
            raise ValueError(f"No exact fingering at measure {b.measure}, beat {b.beat}")
        layers.append(layer)
        prev,rest = b,False
    if not layers:
        return []
    shape = min(layers[-1],key=layers[-1].get)
    path = []
    for layer in reversed(layers):
        path.append(shape)
        shape = layer[shape][1]
    return list(reversed(path))
