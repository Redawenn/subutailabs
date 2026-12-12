import { promises as fs } from "node:fs";
import path from "node:path";

const MAX_LINES = 300;
const SRC_ROOT = path.resolve(process.cwd(), "src");
const TARGET_EXTENSIONS = new Set([".ts", ".tsx"]);

async function walkFiles(dir) {
  const entries = await fs.readdir(dir, { withFileTypes: true });
  const files = [];

  for (const entry of entries) {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      files.push(...(await walkFiles(fullPath)));
      continue;
    }
    if (!entry.isFile()) {
      continue;
    }
    if (TARGET_EXTENSIONS.has(path.extname(entry.name))) {
      files.push(fullPath);
    }
  }

  return files;
}

function toPosixRelative(filePath) {
  return path.relative(process.cwd(), filePath).split(path.sep).join("/");
}

async function main() {
  const files = await walkFiles(SRC_ROOT);
  const violations = [];

  for (const file of files) {
    const raw = await fs.readFile(file, "utf8");
    const lineCount = raw.split(/\r?\n/).length;
    if (lineCount > MAX_LINES) {
      violations.push({ file: toPosixRelative(file), lineCount });
    }
  }

  if (violations.length === 0) {
    console.log(`OK: all TS/TSX files are <= ${MAX_LINES} lines.`);
    return;
  }

  console.error(`FAILED: ${violations.length} TS/TSX file(s) exceed ${MAX_LINES} lines.`);
  for (const violation of violations) {
    console.error(`- ${violation.file} (${violation.lineCount} lines)`);
  }
  process.exit(1);
}

main().catch((error) => {
  console.error("FAILED: line check crashed.");
  console.error(error);
  process.exit(1);
});
