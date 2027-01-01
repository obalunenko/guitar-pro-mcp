"""Stage and validate new scores before publishing them."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import mido


@contextmanager
def staged(target):
    target = Path(target)
    if target.exists():
        raise FileExistsError(target)
    with TemporaryDirectory(dir=target.parent, prefix=".gp-mcp-") as directory:
        temp = Path(directory) / target.name
        yield temp
        # Unlike replace(), link fails if another writer won the race.
        os.link(temp, target)


def audio_features(path, doc):
    tags = {element.localName.lower() for element in doc.getElementsByTagName("*")}
    with ZipFile(path) as archive:
        embedded = any(name.lower().endswith((".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac"))
                       for name in archive.namelist())
    result = []
    if embedded or tags.intersection({"backingtrack", "audiotrack"}):
        result.append("backing audio")
    if "syncpoint" in tags or any(
        node.firstChild and (node.firstChild.nodeValue or "").strip().lower() == "syncpoint"
        for node in doc.getElementsByTagName("Type")
    ):
        result.append("audio sync points")
    return result


def write_project(source, target, doc, verify, assets=None, *, track_history=True, remove_assets=()):
    payload = doc.toxml(encoding="utf-8")
    with staged(target) as temp:
        with ZipFile(source) as src, ZipFile(temp, "x") as out:
            out.comment = src.comment
            for entry in src.infolist():
                if entry.filename in remove_assets:
                    continue
                data = payload if entry.filename == "Content/score.gpif" else src.read(entry)
                out.writestr(entry, data)
            for name, path in (assets or {}).items():
                if name in src.namelist() and name not in remove_assets:
                    raise ValueError("Asset already exists")
                out.write(path, name)
        with ZipFile(temp) as archive:
            if archive.testzip() is not None:
                raise ValueError("Archive verification failed")
        result=verify(temp)
    from history import remember
    try:
        if track_history:
            remember(source,target)
    except OSError:
        # A source can be removed after the verified output has been published.
        pass
    return result


def register_exports(mcp):
    @mcp.tool()
    def export_gp_to_midi(file_path: str, output_path: str) -> dict:
        """Export a GP7/8 .gp to a new MIDI file via optional alphaTab. MIDI omits RSE and backing audio."""
        source, target = Path(file_path), Path(output_path)
        if source.suffix.lower() != ".gp" or target.suffix.lower() not in (".mid", ".midi"):
            raise ValueError("Expected .gp input and .mid or .midi output")
        backend = Path(__file__).with_name("gp_backend")
        node = shutil.which("node")
        if not node or not (backend / "node_modules/@coderline/alphatab").is_dir():
            raise RuntimeError("Install Node 20+ and run npm ci --ignore-scripts --prefix src/gp_backend")
        with staged(target) as temp:
            with temp.open("xb") as out:
                result = subprocess.run([node, str(backend / "midi.mjs"), str(source.resolve())],
                                        stdout=out, stderr=subprocess.PIPE, timeout=30)
            if result.returncode:
                raise ValueError(result.stderr.decode(errors="replace")[-1000:])
            midi = mido.MidiFile(temp)
            if not midi.tracks:
                raise ValueError("No MIDI tracks")
        return dict(status="success", path=str(target), tracks=len(midi.tracks))
