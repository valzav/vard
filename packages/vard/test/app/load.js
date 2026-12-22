// The load command of `vard drive`: makes the database hold exactly the state on stdin.
import { json } from "node:stream/consumers";
import { insert, open } from "./store.js";

const { state } = await json(process.stdin);
const database = open();
database.exec("delete from tenants");
for (const tenant of Object.keys(state.tenants)) insert(database, tenant);
