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
const generator = new alphaTab.midi.MidiFileGenerator(score, settings, handler);
generator.generate();
if (process.argv[3] === "order") {
    process.stdout.write(JSON.stringify(generator.tickLookup.masterBars.map(b => b.masterBar.index)));
} else if (process.argv[3] === "audio") {
    const options = new alphaTab.synth.AudioExportOptions();
    options.sampleRate = 22050;
    options.useSyncPoints = generator.syncPoints.length > 0;
    const synth = new alphaTab.synth.AlphaSynthAudioExporter(options);
    const font = new URL("./node_modules/@coderline/alphatab/dist/soundfont/sonivox.sf2", import.meta.url);
    synth.loadSoundFont(await readFile(font));
    synth.loadMidiFile(midi);
    synth.updateSyncPoints(generator.syncPoints);
    synth.setup();
    for (let i = 0; i <= 1200; i++) {
        const chunk = synth.render(1000);
        if (!chunk || !chunk.samples.length) break;
        if (i === 1200) throw Error("Maximum 20 minutes");
        const data = chunk.samples;
        process.stdout.write(Buffer.from(data.buffer, data.byteOffset, data.byteLength));
    }
} else {
    process.stdout.write(Buffer.from(midi.toBinary()));
}
