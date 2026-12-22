// The database of the application, which the server and the load command open.
import { DatabaseSync } from "node:sqlite";

export function open() {
  const database = new DatabaseSync(new URL("tenants.db", import.meta.url).pathname);
  database.exec("create table if not exists tenants (tenant text primary key)");
  return database;
}

export function insert(database, tenant) {
  database.prepare("insert into tenants (tenant) values (?)").run(tenant);
}
