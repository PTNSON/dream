import { readFileSync } from "node:fs";

// Load the internal credential at runtime; never embed it in a browser bundle.
if (!process.env.DREAM_API_TOKEN?.trim()) {
  const token = readFileSync(process.env.DREAM_API_TOKEN_FILE, "utf8").trim();
  if (!token) throw new Error("The shared API token file is empty.");
  process.env.DREAM_API_TOKEN = token;
}
await import("./server.js");
