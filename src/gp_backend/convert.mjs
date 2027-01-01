import { Console } from "node:console";
import { createRequire } from "node:module";
import { readFile } from "node:fs/promises";
globalThis.console = new Console({stdout:process.stderr,stderr:process.stderr});
const at = createRequire(import.meta.url)("@coderline/alphatab");
const score = at.importer.ScoreLoader.loadScoreFromBytes(await readFile(process.argv[2]), new at.Settings());
if (!score.tracks.length || !score.masterBars.length) throw Error("Empty file");
if (process.argv[3] === "inspect") {
    process.stdout.write(JSON.stringify({tracks:score.tracks.length, bars:score.masterBars.length,
        audio:score.backingTrack?.rawAudioFile?.length ?? 0,
        sync:score.masterBars.flatMap(b=>b.syncPoints?.map(x=>x.syncPointValue.millisecondOffset) ?? [])}));
} else {
    process.stdout.write(Buffer.from(new at.exporter.Gp7Exporter().export(score)));
}
