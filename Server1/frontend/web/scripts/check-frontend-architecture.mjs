import { promises as fs } from "node:fs";
import path from "node:path";

const SRC_ROOT = path.resolve(process.cwd(), "src");
const TARGET_EXTENSIONS = new Set([".ts", ".tsx"]);
const APP_PAGE_MAX_NON_EMPTY_LINES = 40;
const IMPORT_PATTERN = /(?:import|export)\s[\s\S]*?from\s+["']([^"']+)["']/g;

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

function toPosix(value) {
  return value.split(path.sep).join("/");
}

function toPosixRelative(filePath) {
  return toPosix(path.relative(process.cwd(), filePath));
}

function getLayerFromPath(relativePath) {
  if (relativePath.startsWith("src/app/")) {
    return "app";
  }
  if (relativePath.startsWith("src/features/")) {
    return "features";
  }
  if (relativePath.startsWith("src/entities/")) {
    return "entities";
  }
  if (relativePath.startsWith("src/shared/")) {
    return "shared";
  }
  return "unknown";
}

function getLayerFromImport(specifier) {
  if (!specifier.startsWith("@/")) {
    return null;
  }
  if (specifier.startsWith("@/app/") || specifier === "@/app") {
    return "app";
  }
  if (specifier.startsWith("@/features/") || specifier === "@/features") {
    return "features";
  }
  if (specifier.startsWith("@/entities/") || specifier === "@/entities") {
    return "entities";
  }
  if (specifier.startsWith("@/shared/") || specifier === "@/shared") {
    return "shared";
  }
  return null;
}

function getFeatureFromFile(relativePath) {
  const match = relativePath.match(/^src\/features\/([^/]+)\//);
  return match ? match[1] : null;
}

function getFeatureImportParts(specifier) {
  const match = specifier.match(/^@\/features\/([^/]+)(?:\/(.+))?$/);
  if (!match) {
    return null;
  }
  return { feature: match[1], internalPath: match[2] || "" };
}

function extractImportSpecifiers(sourceText) {
  const specifiers = [];
  for (const match of sourceText.matchAll(IMPORT_PATTERN)) {
    specifiers.push(match[1]);
  }
  return specifiers;
}

function countNonEmptyLines(sourceText) {
  return sourceText
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0).length;
}

async function main() {
  const files = await walkFiles(SRC_ROOT);
  const violations = [];

  for (const file of files) {
    const relativePath = toPosixRelative(file);
    const importerLayer = getLayerFromPath(relativePath);
    const importerFeature = getFeatureFromFile(relativePath);
    const sourceText = await fs.readFile(file, "utf8");
    const importSpecifiers = extractImportSpecifiers(sourceText);

    for (const specifier of importSpecifiers) {
      const targetLayer = getLayerFromImport(specifier);
      if (!targetLayer) {
        continue;
      }

      if (importerLayer === "features" && targetLayer === "app") {
        violations.push(
          `${relativePath}: feature layer cannot import app layer (${specifier}).`
        );
      }
      if (importerLayer === "entities" && (targetLayer === "app" || targetLayer === "features")) {
        violations.push(
          `${relativePath}: entities layer cannot import ${targetLayer} layer (${specifier}).`
        );
      }
      if (importerLayer === "shared" && targetLayer !== "shared") {
        violations.push(
          `${relativePath}: shared layer can only import shared layer (${specifier}).`
        );
      }

      const featureImport = getFeatureImportParts(specifier);
      if (!featureImport) {
        continue;
      }

      const importingFromFeature = importerLayer === "features" && importerFeature !== null;
      if (featureImport.internalPath.length > 0) {
        const sameFeatureInternalImport =
          importingFromFeature && importerFeature === featureImport.feature;
        if (!sameFeatureInternalImport) {
          violations.push(
            `${relativePath}: cross-module feature internal import is not allowed (${specifier}).`
          );
        }
      }
    }

    const isAppRoutePage =
      relativePath.startsWith("src/app/(app)/") && relativePath.endsWith("/page.tsx");

    if (!isAppRoutePage) {
      continue;
    }

    const nonEmptyLines = countNonEmptyLines(sourceText);
    if (nonEmptyLines > APP_PAGE_MAX_NON_EMPTY_LINES) {
      violations.push(
        `${relativePath}: app route page too large (${nonEmptyLines} non-empty lines, max ${APP_PAGE_MAX_NON_EMPTY_LINES}).`
      );
    }

    for (const specifier of importSpecifiers) {
      if (specifier.startsWith("@/features/")) {
        const featureImport = getFeatureImportParts(specifier);
        if (featureImport && featureImport.internalPath.length > 0) {
          violations.push(
            `${relativePath}: app route page must import features only via public entry (${specifier}).`
          );
        }
        continue;
      }
      if (specifier.startsWith("@/entities/") || specifier.startsWith("@/shared/")) {
        violations.push(
          `${relativePath}: app route page should compose from feature entrypoints only (${specifier}).`
        );
      }
    }
  }

  if (violations.length === 0) {
    console.log("OK: frontend architecture checks passed.");
    return;
  }

  console.error(`FAILED: ${violations.length} frontend architecture violation(s).`);
  for (const violation of violations) {
    console.error(`- ${violation}`);
  }
  process.exit(1);
}

main().catch((error) => {
  console.error("FAILED: architecture check crashed.");
  console.error(error);
  process.exit(1);
});
