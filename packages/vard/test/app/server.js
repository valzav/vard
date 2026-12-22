// Serves the built interface from dist, the read of the tenants, and the event add_tenant.
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { extname } from "node:path";
import { text } from "node:stream/consumers";
import { insert, open } from "./store.js";

const database = open();
const types = { ".html": "text/html", ".js": "text/javascript" };

function tenants() {
  return database.prepare("select tenant from tenants").all();
}

function refusal(actor, tenant) {
  if (actor !== "administrator") return "not_permitted";
  if (tenants().some((other) => other.tenant === tenant)) return "tenant_on_list";
  if (tenant === "" || tenant === "admin" || tenant.includes("/") || tenant.startsWith(".")) return "name_not_addressable";
  return null;
}

async function respond(request, response) {
  const { pathname } = new URL(request.url, "http://localhost");
  const json = (status, body) => response.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(body));
  if (pathname === "/api/tenants") return json(200, tenants());
  if (pathname === "/api/add_tenant") {
    const { tenant } = JSON.parse(await text(request));
    const code = refusal(/\bactor=(\w+)/.exec(request.headers.cookie ?? "")?.[1], tenant);
    if (code) return json(409, { code });
    insert(database, tenant);
    return json(200, {});
  }
  const file = pathname === "/" ? "/index.html" : pathname;
  try {
    const content = await readFile(new URL(`dist${file}`, import.meta.url));
    // The strict policy shows that the package needs no weaker one.
    response.writeHead(200, { "content-type": types[extname(file)], "content-security-policy": "default-src 'self'" }).end(content);
  } catch {
    response.writeHead(404).end();
  }
}

const server = createServer((request, response) => {
  respond(request, response).catch((error) => {
    console.error(error);
    response.writeHead(500).end();
  });
});
server.listen(Number(process.env.PORT ?? 0), "127.0.0.1", () => console.log(`http://127.0.0.1:${server.address().port}`));
