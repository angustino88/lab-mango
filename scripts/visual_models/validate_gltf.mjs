// Run the Khronos glTF validator on every .glb in a folder (the output of export_reference_models.py).
//
//   npm install --no-save gltf-validator@2
//   node scripts/visual_models/validate_gltf.mjs /tmp/reference-models
//
// Prints one line per file with errors, warnings and infos, the issue codes of any file that is not clean,
// and exits with 1 when a file has an error.
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import validator from "gltf-validator";

const folder = process.argv[2];
if (!folder) {
  console.error("Usage: node validate_gltf.mjs <folder>");
  process.exit(2);
}

const files = (await readdir(folder)).filter((name) => name.endsWith(".glb")).sort();
let failed = 0;
const codes = new Map();
for (const name of files) {
  const bytes = new Uint8Array(await readFile(path.join(folder, name)));
  const report = await validator.validateBytes(bytes, { uri: name, maxIssues: 50 });
  const { numErrors, numWarnings, numInfos, messages } = report.issues;
  if (numErrors) failed += 1;
  for (const message of messages) {
    const key = `${["error", "warning", "info", "hint"][message.severity]} ${message.code}`;
    codes.set(key, (codes.get(key) ?? 0) + 1);
  }
  if (numErrors || numWarnings) {
    console.log(`${name}: ${numErrors} errors, ${numWarnings} warnings, ${numInfos} infos`);
    for (const message of messages.filter((m) => m.severity <= 1).slice(0, 5)) {
      console.log(`  ${message.code} ${message.pointer ?? ""} ${message.message}`);
    }
  }
}
console.log(`\n${files.length} files, ${failed} with errors.`);
for (const [key, count] of [...codes].sort()) console.log(`  ${key}: ${count}`);
process.exit(failed ? 1 : 0);
