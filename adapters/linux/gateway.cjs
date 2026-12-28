// For a separately verified PiCode release using Node fetch. Never log URLs or requests.
const { createHash } = require("node:crypto");
const digest = value => createHash("sha256").update(value).digest("hex");
const request = globalThis.fetch;
const { TEAM_GATEWAY, TEAM_BOOTSTRAP } = process.env;

globalThis.fetch = async (input, init) => {
  const url = new URL(input.url || input);
  const method = (init?.method || input.method || "GET").toUpperCase();
  // A fixed, bodyless bootstrap GET is the only exception to the inference origin.
  const bootstrap = method === "GET" && !init?.body && !input.body &&
    !url.search && digest(url.href) === TEAM_BOOTSTRAP;
  if (digest(url.origin) !== TEAM_GATEWAY && !bootstrap) {
    throw new Error("Unapproved request destination");
  }
  return request(input, { ...init, redirect: "error" });
};
