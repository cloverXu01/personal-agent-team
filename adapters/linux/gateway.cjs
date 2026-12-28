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
  // Selector labels can outlive their mapping. Check the actual outbound
  // model before sending; never log request contents or model responses.
  if (method === "POST" && process.env.TEAM_WIRE_MODEL) {
    const body = Buffer.isBuffer(init?.body) ? init.body.toString("utf8") : init?.body;
    let matches = false;
    try {
      matches = typeof body === "string" && JSON.parse(body)?.model === process.env.TEAM_WIRE_MODEL;
    } catch {
      // Do not propagate parser errors that may include input.
    }
    if (!matches) {
      throw new Error("Unapproved model binding");
    }
  }
  return request(input, { ...init, redirect: "error" });
};
