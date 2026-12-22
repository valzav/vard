// The send command of `vard drive`: sends the attempt on stdin to the running server.
import { json } from "node:stream/consumers";

const { attempt } = await json(process.stdin);
const response = await fetch(new URL(`/api/${attempt.event}`, process.env.APP_URL), {
  method: "POST",
  headers: attempt.actor === undefined ? {} : { cookie: `actor=${attempt.actor}` },
  body: JSON.stringify(attempt.args),
});
const body = await response.json();
console.log(JSON.stringify(response.ok ? { response: body } : { refused: body.code }));
