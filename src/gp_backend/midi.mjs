import { Console } from "node:console";
import { createRequire } from "node:module";
import { readFile } from "node:fs/promises";

globalThis.console = new Console({ stdout: process.stderr, stderr: process.stderr });
const alphaTab = createRequire(import.meta.url)("@coderline/alphatab");
const settings = new alphaTab.Settings();
const bytes = await readFile(process.argv[2]);
const score = alphaTab.importer.ScoreLoader.loadScoreFromBytes(bytes, settings);
if (!score.tracks.length || !score.masterBars.length) {
    throw new Error("No tracks or measures");
}
const midi = new alphaTab.midi.MidiFile();
midi.format = alphaTab.midi.MidiFileFormat.MultiTrack;
const handler = new alphaTab.midi.AlphaSynthMidiFileHandler(midi, true);
new alphaTab.midi.MidiFileGenerator(score, settings, handler).generate();
process.stdout.write(Buffer.from(midi.toBinary()));
