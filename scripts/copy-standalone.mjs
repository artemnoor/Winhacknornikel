import { cp, mkdir, rm } from "fs/promises";
import { existsSync } from "fs";

const standaloneRoot = ".next/standalone";
const staticSource = ".next/static";
const staticTarget = ".next/standalone/.next/static";
const publicSource = "public";
const publicTarget = ".next/standalone/public";

if (!existsSync(standaloneRoot)) {
  throw new Error("Missing .next/standalone. Run `next build` before copying runtime assets.");
}

await mkdir(".next/standalone/.next", { recursive: true });

if (existsSync(staticSource)) {
  await rm(staticTarget, { recursive: true, force: true });
  await cp(staticSource, staticTarget, { recursive: true });
}

if (existsSync(publicSource)) {
  await rm(publicTarget, { recursive: true, force: true });
  await cp(publicSource, publicTarget, { recursive: true });
}
