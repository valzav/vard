// The perform command of `vard drive`: performs the case on stdin in a browser.
import { perform } from "vard";

const url = process.env.APP_URL ?? "http://localhost:3000";

await perform({
  url,
  async signIn(page, actor) {
    await page.context().addCookies([{ name: "actor", value: actor, url }]);
  },
  async answer(response, event) {
    if (new URL(response.url()).pathname !== `/api/${event}`) return null;
    const body = await response.json();
    return response.ok() ? { response: body } : { refused: body.code };
  },
  texts: { "Tenant.tenant": "Name" },
  timeout: 5000,
});
