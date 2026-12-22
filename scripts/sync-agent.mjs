// The extension folder is the single source of the agent; the in-app demo serves a copy of it.
import { copyFileSync, mkdirSync } from "node:fs";

mkdirSync("public/agent", { recursive: true });
for (const file of ["engine.js", "panel.html", "panel.js", "panel.css"]) copyFileSync(`extension/${file}`, `public/agent/${file}`);
