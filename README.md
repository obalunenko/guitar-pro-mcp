# Guitar Pro MCP

This fork of [wegitor/guitar-pro-mcp](https://github.com/wegitor/guitar-pro-mcp) adds native Guitar Pro 8 score editing and RSE effects alongside the PyGuitarPro tools. The server works with files on disk. It does not control playback or update an open Guitar Pro window.

## Install in Codex with Task

On macOS or Linux, install Task v3, Python 3.10+, Git, tar, uv, Node.js 20+
with npm, and the Codex CLI. Run these commands from a trusted checkout.

```sh
task install
task status
```

Restart Codex after registration to load the new tools. The installer uses the
committed HEAD, ignores uncommitted edits, and keeps the working tree intact.
It builds a fresh Python 3.12 environment with music21, installs alphaTab from
the npm lockfile, and runs the unit and integration suites before switching the
`guitar-pro` entry. Other Codex servers are unchanged.

- `task update` fetches the latest develop commit from origin and installs it
  without checking out or pulling into your working branch.
- `task rollback` swaps the active and previous registrations without downloading
  packages. Keep the previous checkout or release directory for rollback.
- `task test` runs the same checks in your checkout using its existing .venv
  and src/gp_backend/node_modules. Install requirements-analysis.txt first.
- `task status` shows the registered command and installed revision.

Releases live under `~/.local/share/guitar-pro-mcp` by default. Override with
`GP_MCP_HOME` for a separate release directory. To isolate Codex settings too,
set `CODEX_HOME` to a separate Codex profile. Older releases stay on disk.
The installer copies the registered GP8 template or falls back to the checkout's
`src/template.gp`. Set `GP8_TEMPLATE` to override it. Without a template the server
generates an empty electric guitar score with alphaTab. Custom settings such as tool allowlists
and additional environment variables stop automatic replacement.

## Run from a checkout

Use Python 3.12 and uv. From the repository root run the following commands.

```sh
uv sync --python 3.12
npm ci --prefix src/gp_backend --ignore-scripts --no-fund --no-audit
uv run python verify.py
uv run python -m unittest discover -s tests
uv run python guitar_pro_stdio.py
```

The last command waits for an MCP client on stdio. To register a separate development instance in Codex, run this from the checkout after setup.

```sh
codex mcp add guitar-pro-dev -- "$PWD/.venv/bin/python" "$PWD/guitar_pro_stdio.py"
```

## Native GP8 projects

Use absolute paths and a new output filename for each write. Measures, beats, voices and tracks start at zero. String 1 is the highest string.

| Tool | Scope |
| --- | --- |
| `create_gp8_score` | Create a fretted track from complete bars using an instrument preset |
| `compact_gp8_score` | Preview unreachable bars, voices, beats, rhythms and notes. Pass a new output_path to remove them while retaining shared IDs and assets |
| `read_gp8_score` | Inspect notes, rests and effects on a single-staff fretted track |
| `edit_gp8_notes` | Change frets and strings while keeping existing articulations |
| `write_gp8_bars` | Replace a whole voice in existing bars, including its previous beat markings |
| `get_gp8_sounds` | Inspect the RSE chain |
| `set_gp8_guitar_sound` | Apply the distortion preset or keep other effects and adjust digital delay |

Choose `instrument` from `electric` (default), `seven`, `eight`, `bass`, `bass5`, `acoustic`, `classical` and `banjo`.
Use `tuning_high_first` to override the preset, in string-number order. Seven or eight pitches automatically select an extended electric guitar.
Only the six-string electric preset uses your optional local template. Other presets need Node and alphaTab. Bass, acoustic, classical and banjo start with MIDI sounds.

Editing a tied note updates its whole chain across bar lines. Apply one edit per chain. Edits can leave unused XML entries. The archive limit is 128 MiB uncompressed. To customize new scores, set the server environment variable `GP8_TEMPLATE` to an absolute path to your own blank GP8 file with one six-string electric guitar track, one bar and one tempo automation. Alternatively use `src/template.gp` in a checkout. The template is local and excluded from version control. New scores inherit its sound chain, metadata and embedded assets. Use a dedicated clean template. Reading and editing existing scores require no template.

GP8 and RSE writes validate a temporary archive and publish it using a hard link on the same filesystem. Existing files are never replaced. Use a local filesystem supporting hard links. The reader reports detected backing audio and sync points in `audio_features`. Replacing bars in flagged projects requires `allow_lossy=true`. Check synchronization in Guitar Pro afterwards.

## GP8 RSE

Each edit takes an input `file_path` and an unused `output_path`. Use the resulting file as input to the next call. Indexes start at zero. Values are normalized from 0 to 1. Use a track already configured for RSE.

| Tool | Behavior |
|---|---|
| `list_gp8_effects` | List 61 GPIF identifiers with observed parameter counts, optionally augmented from a local file. The catalog covers a subset of Guitar Pro. |
| `get_gp8_effect_chain` | Read slots, bypass state, initial mixer and track sound events. Empty slots read as null. |
| `set_gp8_effect_chain` | Replace up to six slots in order. Each entry has id, parameters and optional bypass. An empty array clears the chain. |
| `set_gp8_effect_parameters` | Patch one effect by control name or slot. Example patch for the third parameter is `{"2":0.23}`. Toggle bypass independently. |
| `set_gp8_amp` | Replace the selected amp or append one. All 12 listed amps have editable starting values. These are project defaults rather than factory presets. See starting_parameters in list_gp8_effects. Use controls to patch the current amp by name. |
| `set_gp8_mixer` | Change volume and pan on E56 strips and update their start events. Center is 0.5. Playback state is Default, Mute or Solo. Later events are retained. |
| `save_gp8_preset` | Write a new `preset_path` in gp8-chain-1 JSON format. Stores effect order, values and bypass. Excludes empty slots, soundbanks, automation and mixer. |
| `load_gp8_preset` | Apply a JSON chain to an existing sound or pass `new_sound_name` to clone it with a distinct label and return its index. |
| `copy_gp8_sound` | Append a complete sound from a compatible GP8 donor. Specify donor_path, donor_track, donor_sound and a unique name. Requires installed soundbanks. External assets are excluded. |
| `set_gp8_sound_automation` | Use bar, sound_index and optional fractional position (0 inclusive to 1 exclusive) in each change. Other positions are preserved. Forced sound selection must be disabled. |

Example workflow for a two-bar project with one existing sound. Save a chain to JSON, then use the following arguments to create a second sound and schedule it.

```json
{"file_path":"/tmp/original.gp","preset_path":"/tmp/lead.json","new_sound_name":"Solo","output_path":"/tmp/parts.gp"}
```

```json
{"file_path":"/tmp/parts.gp","changes":[{"bar":0,"sound_index":0},{"bar":1,"sound_index":1}],"output_path":"/tmp/final.gp"}
```

Full chain replacement discards previous effect-specific XML. Use a parameter patch to preserve unrelated fields. Pass up to twelve GP8 files as `donor_paths` to `list_gp8_effects` and search by model or control with `query`. The response includes the donor parameter layouts. Pass the same paths to `set_gp8_effect_chain` or `load_gp8_preset` to use those layouts. The first donor with matching ID and parameter count supplies the effect XML. This does not install missing soundbanks. MIDI export omits RSE.

### Named RSE controls

Use `list_gp8_effects` for the model-specific `controls` map (name to index) and discrete `channels` values. `get_gp8_effect_chain` returns normalized values by name alongside the raw array. Unknown layouts retain indexed access only. Existing positional arrays and JSON presets remain compatible.

Patch the current amp in place using `set_gp8_amp`. Omit `amp_id` and the full array to preserve the model, bypass and all other settings.

```json
{
  "file_path": "/tmp/source.gp",
  "output_path": "/tmp/lead.gp",
  "controls": {"gain": 0.72, "bass": 0.42, "middle": 0.63, "treble": 0.55, "presence": 0.44}
}
```

For example, British Stack has channel, gain, bass, middle, treble, presence, volume and reverb in that order. Recti uses mid and master and has no built-in reverb slot. Amp EQ names accept mid/middle/midrange, bass/low and treble/high where present. Select Modern's crunch channel with `"channel": 0.5`.

Use `set_gp8_effect_parameters` for any individual slot. For Digital Delay the patch `"parameters":{"time":0.25,"feedback":0.3,"mix":0.15}` corresponds to d_time, regen and level. All values are normalized, including time. EQ bands use keys like `hz_1600`. Names are case-insensitive. Address each parameter only once per call.

## Optional GP7 and GP8 MIDI export

`export_gp_to_midi(file_path, output_path)` uses alphaTab in a separate Node 20+ process. It reads a .gp file and writes a new .mid file. It leaves the native GP8 writer and the current legacy session untouched. MIDI omits RSE and backing audio. Install and test from the checkout with a real local GP8 template.

```sh
npm ci --ignore-scripts --prefix src/gp_backend
GP8_TEMPLATE=/absolute/path/to/blank.gp TEST_ALPHATAB=1 uv run python verify.py
```

## GP8 project editing

Use `get_gp8_project` to inspect track IDs, metadata, sections, time signatures and tempo events. Pass zero-based positions to `edit_gp8_project`. Example arguments follow.

```json
{
  "file_path": "/tmp/source.gp",
  "output_path": "/tmp/arrangement.gp",
  "metadata": {"album": "Demo"},
  "tracks": [{"index": 0, "add": true, "name": "Solo"}],
  "append_bars": 2,
  "bars": [{"index": 1, "tempo": 132, "section": "Solo", "letter": "B", "accidentals": -1}]
}
```

New parts inherit an existing single-staff guitar's sound and tuning. They start with empty bars. Use `write_gp8_bars` to fill them. Existing custom print views are preserved without generating additional part layouts. A track edit can also specify `transpose` in semitones or `tuning_high_first` with the original string count. Retuning keeps frets and updates pitches. Capos, trills, harmonics and out-of-range pitches may prevent these edits. Time changes such as `"time":[3,4]` affect a single empty measure. Tempo events are set at the start of the given measure. Use an empty section name to remove a marker.

## GP8 guitar techniques

Both `create_gp8_score` and `write_gp8_bars` take arrays of complete measures. Notes on a beat can use all five harmonic types, palm mute, tapping, legato, dead notes, ghost notes, accents, staccato, let-ring and vibrato (`true`, `Slight` or `Wide`). Specify `trill_fret` on the same string. Slide values are `shift`, `legato`, `into_below`, `into_above`, `out_down`, `out_up`, `pick_down`, `pick_up`.

- `tie` takes `start`, `continue` or `end`. Write both ends together on consecutive beats with the same string and fret, including across bar lines.
- `bend_curve` on a note and `whammy` on a beat take start, middle and end pitch offsets in semitones. Middle plateau positions `offset1` and `offset2` are percentages (default 50). Use `{"start":2,"middle":2,"end":0}` for pre-bend release or `{"middle":-3,"end":-6}` for a dive. Simple `bend` and `dip` remain available.
- Beat fields include `pick` or chord `brush` (`Up` or `Down`), `tremolo_picking` (8, 16 or 32), and `grace` (`BeforeBeat` or `OnBeat`). Grace notes precede a principal beat and add no metrical duration.
- Set `"tuplet":{"num":3,"den":2}` on each of three triplet beats. Metrical lengths use exact fractions. A brush denotes a strummed chord. Write picked arpeggios as individual beats.

## Legacy projects

Use `load_guitar_pro` and `save_guitar_pro` with .gp3, .gp4 or .gp5 files. The session keeps one active score. Use `add_gp_notes` for an atomic batch and `set_gp_tuning` for string pitches. JSON uses the gp-score-1 schema. MIDI export includes tempo changes. Check playback and articulations separately.

## Verification

`verify.py` starts a local MCP subprocess and exercises temporary GP5, GP8, JSON and RSE files. The integration and stdio suites exercise all 79 tools across the two runs. Review exported scores in Guitar Pro before relying on playback.

## Upstream documentation

The following reference is retained for the original server. The setup and format guidance above takes precedence for this fork.

# Guitar Pro MCP Server

A Message Control Protocol (MCP) server for manipulating Guitar Pro files. This server provides a set of tools for opening, modifying, and saving Guitar Pro files through a standardized interface.

> **Note**: Currently, only Guitar Pro 5 (.gp5) format has been tested. Support for other formats (.gp3, .gp4) may be limited or untested.

## Features

- Load and save Guitar Pro files
- Get song information (title, artist, tracks, etc.)
- Extract notes from tracks
- Create new songs and add tracks
- Manipulate track properties
- Export to MIDI format
- Export/Import to/from JSON format

## Requirements

- Python 3.11 or higher
- PyGuitarPro library
- MCP Python SDK 2.x
- MIDI support (mido library)
- uv (recommended for package management)

## Installation

### Using uv (Recommended)

1. Install uv if you haven't already:
```bash
pip install uv
```

2. Create and activate a virtual environment:
```bash
# Create virtual environment
uv venv

# Activate virtual environment
# On Unix/macOS:
source .venv/bin/activate
# On Windows(cmd):
call .venv\Scripts\activate.bat
```

3. Install the package:
```bash
uv pip install .
```

### Running the Server

You can run the server using uv directly:
```bash
uv --directory <project_path> run -m src.run_mcp_server
```

For example, on Windows:
```bash
uv --directory C:\path\to\guitar_pro_mcp2 run -m src.run_mcp_server
```

Or using the Python module directly after installation:
```bash
python -m src.run_mcp_server
```

### Using pip

```bash
pip install guitar-pro-mcp
```

### From source

1. Clone the repository:
```bash
git clone https://github.com/yourusername/guitar-pro-mcp.git
cd guitar-pro-mcp
```

2. Install the package:
```bash
# Install in development mode with all dependencies
pip install -e ".[dev]"

# Or install without development dependencies
pip install -e .
```

2. Connect to the server using an MCP client.

## Usage(Direct)

1. Start the MCP server:
```bash
python src/run_mcp_server.py
```

2. Connect to the server using an MCP client.

## Available MCP Tools

### File Operations
- `load_guitar_pro`: Load a Guitar Pro file
  - Parameters: `file_path` (path to the .gp5 file)
  - Returns: Success/error message
  
- `save_guitar_pro`: Save the current song to a Guitar Pro file
  - Parameters: `file_path` (path to save the file)
  - Returns: Success/error message

### Song Information
- `get_song_info`: Get basic information about the currently loaded song
  - Returns: Dictionary containing title, artist, album, copyright, subtitle, notice, and track count
  
- `get_song_statistics`: Get detailed statistics about the current song
  - Returns: Dictionary containing track counts, measure counts, note counts, and detailed track information

### Track Operations
- `get_gp_tracks`: Get a list of tracks in the current Guitar Pro song
  - Returns: List of tracks with their name, index, strings, and instrument
  
- `get_track_notes`: Get all notes from a specific track
  - Parameters: `track_index` (index of the track)
  - Returns: List of notes with their properties (measure, beat, string, value, etc.)
  
- `add_gp_track`: Add a new track to the Guitar Pro song
  - Parameters: `name` (name of the track)
  - Returns: Success message and track index
  
- `set_track_properties`: Set properties of a track
  - Parameters:
    - `track_index`: Index of the track
    - `name`: New track name (optional)
    - `instrument`: Instrument ID (optional)
    - `volume`: Volume level (optional)
    - `pan`: Pan position (optional)
  - Returns: Success/error message

### Measure Operations
- `add_gp_measure`: Add a new measure to the Guitar Pro song
  - Returns: Success message and measure index

- `set_gp_time_signature`: Set the time signature for a measure
  - Parameters: `measure_index`, `numerator`, `denominator`
  - Returns: Success/error message

- `set_gp_key_signature`: Set the key signature for a measure
  - Parameters: `measure_index`, `key`
  - Returns: Success/error message

- `set_gp_tempo`: Set the tempo for a measure
  - Parameters: `measure_index`, `tempo`
  - Returns: Success/error message

### Note Operations
- `add_gp_note`: Add a note to a specific track and measure
  - Parameters:
    - `track_index`: Index of the track
    - `measure_index`: Index of the measure
    - `string`: String number
    - `fret`: Fret number
    - `duration`: Note duration (default: 4)
    - `voice_index`: Voice index (default: 0)
    - `beat_index`: Beat index (default: 0)
  - Returns: Success/error message

### Export/Import Operations
- `export_to_midi`: Export the current song to MIDI format
  - Parameters: `file_path`
  - Returns: Success/error message

- `export_to_json`: Export the current song to JSON format
  - Parameters: `file_path`
  - Returns: Success/error message

- `import_from_json`: Import a song from JSON format
  - Parameters: `file_path`
  - Returns: Success/error message

### Tab Operations
- `get_track_tab`: Generate ASCII tab representation of a track
  - Parameters: `track_index`
  - Returns: ASCII tab representation as string

### Song Structure Management
- `add_repeat_group`: Add a repeat group to the song
  - Parameters:
    - `start_measure`: Starting measure index
    - `end_measure`: Ending measure index
    - `repeat_type`: Type of repeat ("normal", "alternate", "repeat_1st", "repeat_2nd")
    - `repeat_count`: Number of times to repeat (default: 2)
    - `endings`: List of ending numbers (optional)
  - Returns: Success/error message

- `get_repeat_groups`: Get all repeat groups in the song
  - Returns: List of repeat group objects with their properties

- `add_section`: Add a section to the song
  - Parameters:
    - `start_measure`: Starting measure index
    - `end_measure`: Ending measure index
    - `name`: Section name
    - `text`: Optional section text
    - `color`: Optional section color as RGB tuple
  - Returns: Success/error message

- `get_sections`: Get all sections in the song
  - Returns: List of section objects with their properties

- `add_coda`: Add a coda marker to a measure
  - Parameters: `measure_index`
  - Returns: Success/error message

- `add_double_bar`: Add a double bar line to a measure
  - Parameters: `measure_index`
  - Returns: Success/error message

- `get_song_structure`: Get the complete song structure
  - Returns: Dictionary containing:
    - `sections`: List of all sections
    - `repeat_groups`: List of all repeat groups
    - `markers`: List of all markers (codas, double bars, etc.)

### Metadata and Lyrics
- `set_lyrics`: Set the lyrics for the current song
  - Parameters: `lyrics` (string containing the lyrics)
  - Returns: Success/error message
  
- `get_lyrics`: Get the lyrics of the current song
  - Returns: The lyrics as a string
  
- `set_page_setup`: Set the page setup for the current song
  - Parameters: `page_setup` (dictionary containing page setup properties)
  - Properties include: pageSize, pageMargin, scoreSizeProportion, headerAndFooter, title, subtitle, artist, album, words, music, wordsAndMusic, copyright, pageNumber
  - Returns: Success/error message
  
- `get_page_setup`: Get the page setup of the current song
  - Returns: Dictionary containing page setup properties
  
- `set_advanced_metadata`: Set advanced metadata for the current song
  - Parameters: `metadata` (dictionary containing metadata properties)
  - Properties include: subtitle, words, music, tab, instructions, notice
  - Returns: Success/error message
  
- `get_advanced_metadata`: Get advanced metadata of the current song
  - Returns: Dictionary containing metadata properties

### Chord Operations
- `add_chord`: Add a chord to a specific beat
  - Parameters:
    - `track_index`: Index of the track
    - `measure_index`: Index of the measure
    - `beat_index`: Index of the beat
    - `chord_data`: Dictionary containing chord properties
  - Chord properties include: name, root, type, extension, bass, tonality, fifth, ninth, eleventh, firstFret, strings, barres, fingerings
  - Returns: Success/error message

- `get_chord`: Get the chord from a specific beat
  - Parameters:
    - `track_index`: Index of the track
    - `measure_index`: Index of the measure
    - `beat_index`: Index of the beat
  - Returns: Dictionary containing chord properties

Claude configuration (with uv run):
```json
{
    "mcpServers": {
        "guitar-pro-mcp": {
            "type": "stdio",
            "command": "uv",
            "args": [
                "--directory",
                "<path to folder>",
                "run",
                "-m",
                "src.run_mcp_server"
            ]
        }
    }
}
```

Claude configuration (direct usage):
```json
{
    "mcpServers": {
        "guitar-pro-mcp": {
            "type": "stdio",
            "command": "python",
            "args": [
                "<path to folder>\\src\\run_mcp_server.py"
            ]
        }
    }
}
```


### Claude configuration (with uv run):
```json
{
    "mcpServers": {
        "guitar-pro-mcp": {
            "type": "stdio",
            "command": "uv",
            "args": [
                "--directory",
                "<path to folder>",
                "run",
                "-m",
                "src.run_mcp_server"
            ]
        }
    }
}
```

## Implementation Details

The implementation uses the PyGuitarPro library to parse and manipulate Guitar Pro files. The MCP server provides a simple API to access the functionality of the PyGuitarPro library.

## License

This project is licensed under the MIT License.

## Fretted parts and exchange

All track, measure, voice and beat indexes start at zero. String 1 is the highest
string. Omit `source` for the in-memory legacy session. Pass a native GP8
`source` and a new `output_path` for file edits. Save legacy edits separately.

- `get_measures` returns offsets within each bar in 960 ticks per quarter.
  `analyze_track` counts chords and separates single notes at MIDI 48.
  `find_playability_issues` flags jumps, stretches, collisions and overlapping voices.
- `suggest_fingering` and `retune_track` preview changes. Pass `apply=true` to commit.
  Choose lowest_fret, highest_string, lowest_string, stay_in_position or phrase_aware.
  The search keeps up to 24 shapes per beat. Merge overlapping voices first.
  The default `mode="preserve_pitch"` keeps pitch. Natural harmonics, legacy taps, trills, slides and grace notes require their original string and tuning. Other supported harmonics follow the fretted pitch.
  Use `mode="preserve_fingering"` to keep every string and fret, including open
  strings. Keep the same number of strings. For E standard to Eb standard pass
  `tuning_high_first=[63,58,54,49,44,39]`. For Drop D pass `[64,59,55,50,45,38]`.
  The preview reports old and new fretted MIDI pitches. Only the selected track changes.
- `arrange_track` actions duplicate, rhythm, split and split_parts create new tracks.
  Split extracts the highest note by default. Split_parts moves single-note beats.
  Monophonic retains the highest note per selected beat. Select notes with strings,
  min_midi, beat and voice. Move and merge_voices need aligned rhythms.
  Copy and repeat replace existing destination bars at `at` with matching meters.
  Import_track reads a compatible legacy donor. Delete_notes and delete_track
  take effect immediately in the working session.
- `export_musicxml` writes selected TAB parts. `import_musicxml` replaces the
  legacy session with selected score-partwise parts (up to seven strings, two voices,
  explicit rests, single dots and supported tuplets). Tempo events on beat boundaries are supported. Vibrato and palm mute
  use other-technical text for round trips through this server. Audio, RSE and
  complex playing effects can be lost.
- `create_guitar_part` accepts aligned numeric ASCII rows or compact string:fret
  tokens separated by spaces, plus for a chord and dash for a rest. Aligned TAB
  uses equal durations per attack. Bars are regrouped into 4/4. Alternatively use
  chord symbols and block, arpeggio or pedal patterns. Preview before replacing
  the session with `apply=true`. Tunings include standard, eb, drop_d, bass and seven.
  Legacy note effects support slap_pop values slapping and popping.
- `analyze_harmony` estimates key by duration-weighted pitch class correlation
  and labels chord sets per meter beat and bar. Estimates use fretted pitches,
  ignoring bends and other sounding effects. For the optional music21 engine,
  run `uv run --with-requirements requirements-analysis.txt python guitar_pro_stdio.py`
  and request `engine="music21"`. The default engine runs offline.

## Score operations and practice

- `edit_gp8_timeline` inserts or deletes bars, imports a fretted part from a
  second GP8 with matching meters, or combines voices using binary durations and common tuplets.
  The merge splits sustained notes using ties. Collisions, incompatible effects
  and unsupported subdivisions fail before publication. Check repeat boundaries,
  custom layouts, lyrics and automation after structural edits. Donor audio
  assets and later mix automation are outside the track transfer.
- `automate_gp8_mix` sets tempo, E56 pan and volume at fractional bar positions.
  `import_gp8_effects` lists effects from reference GP8 projects and can append
  selected slots with their original settings.
- `practice_track` estimates difficulty on a 0–100 heuristic scale at a supplied
  tempo. The plan suggests alternate picking, skips linked legato attacks and groups possible barres.
  Position search keeps adjacent legato notes on the same string. Check reach manually. Annotate writes the markings, simplify keeps
  the highest pitch per beat and voice, exercise repeats a range across the score.
- `set_capo` uses a full capo and relative frets. For GP8, pass `strings=[2,3]` and `fret=2` to write partial capo flags without changing TAB. Clear with `strings=[]` and `fret=0`.
  Remove partial capo before pitch-dependent edits. Check playback in Guitar Pro.
- `score_versions` keeps up to 256 links and deduplicated score snapshots in
  `GP_MCP_HOME/history.sqlite3` (default `~/.local/share/guitar-pro-mcp`). Snapshots include
  embedded media. Individual files up to 128 MiB are eligible. Oldest snapshots expire
  after 512 MiB of stored payload. Keep separate backups and use new output paths.
  Undo and redo recover missing files by hash when a snapshot exists. Changed files
  fail verification. Read-only storage supports process-local links only.
  Compare shows changed categories and a line diff for metadata, timing, track names,
  selected track notes and sound, plus GP8 backing assets and sync points.
- `convert_to_gp8` converts GP6 GPX, GP7 and legacy scores via alphaTab. Check playback and layout.
- `import_midi` accepts one track_index or 1–16 distinct pitched tracks in track_indices.
  Example: `{"track_indices":[1,2],"tunings_high_first":[[64,59,55,50,45,40],[43,38,33,28]]}`.
  Use one shared tuning_high_first or one tuning per part. The legacy session
  supports 1–7 strings, sixteenth quantization and bar-aligned meter changes.
  Shorter parts receive rests. Identical unisons remain separate on distinct strings.
  Percussion channel 10 is skipped. Impossible shapes fail before replacing the session.
- Exchange multiple MusicXML parts with track_indices or part_indices. Use `.mxl`
  for compressed scores. Articulations include accent, staccato, palm mute, vibrato,
  natural harmonics, tapping, basic bends and fingering. Ghost, dead, let ring and
  legato origin use other-technical labels. GP8 export scales divisions for fractional
  ticks and supports multiple dots. Legacy import requires at most two voices,
  single dots and supported tuplets. Grace notes need manual conversion.

## Local audio and export

`analyze_audio` estimates the pulse, major/minor key, triads, suspended chords, seventh chords and repeated
patterns of 1–16 bars (pattern_bars defaults to 4) from local WAV/MP3 input. The DSP module in src/audio_analysis.py
has no MCP or GP dependency. Beat phase may be off by a beat or half/double time.
Supply bpm, first_beat (seconds) and beats_per_bar to correct the grid. Section role_hint
uses repeated patterns and RMS contrast to suggest verse or chorus and possible
intro, bridge or outro. It stays null when evidence is insufficient. Limits are 20 minutes
and 120 MiB. No recording is uploaded.

`add_gp8_backing` embeds the original file in a new GP8 archive. Pass bpm and
offset_seconds or one increasing bar_seconds timestamp per played measure.
Repeated bars require separate timestamps in playback order, including alternate endings. Review alignment in Guitar Pro.
Use `edit_gp8_backing` with action `inspect`, `resync`, `replace` or `detach` for a single embedded WAV/MP3.
Provide a fresh output_path for edits and audio_path for replacement. Resync and replacement use bpm
(default 120) with offset_seconds or explicit bar_seconds. Detach before inserting or deleting bars,
then reattach the source audio using revised timings.
The complete uncompressed project must fit the existing 128 MiB limit.

`export_preview` accepts a new PDF, WAV or MP3 path. PDF uses alphaTab engraving
and the bundled Bravura font to print staff and TAB together on A4.
WAV/MP3 uses the alphaTab SoundFont synthesizer with pitch bends. Set
`backing_volume` from 0 (default) to 2 for embedded WAV/MP3. The preview
does not emulate RSE. For native sound, open the score in Guitar Pro 8 and
choose File → Export → Audio. Check the count-in, metronome and track selection.
MP3 encoding uses FFmpeg (system binary or imageio-ffmpeg).

### Native acceptance checks

Open a disposable score in GP8. Verify guitar tuning, bar duration, RSE
and the selected sound on either side of a switch. Save As to a fresh path.
Inspect both files with `read_gp8_score`, `get_gp8_effect_chain` and
`node src/gp_backend/convert.mjs FILE inspect`. Compare the title, note
effects, sync points and embedded audio bytes. GP8 can drop ordinary text
in fields such as Title and EmbeddedFilePath, so preserve CDATA there.
A successful alphaTab import alone does not verify native playback.

## Maintenance and releases

CI runs lint, unit tests and MCP integration tests on pull requests and pushes
to main and version tags. The coverage artifact contains branch and line information.
Weekly Dependabot updates target develop once GitHub reads the configuration
from the default branch. To release, update the project version, review the
changes and push a matching vMAJOR.MINOR.PATCH tag on the reviewed commit.
The tag workflow retests, verifies the version and publishes a GitHub release
with the wheel, source distribution, checkout ZIP and checksums.
