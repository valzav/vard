import type { Reads, Send } from "./generated/connection";
import { refusal } from "./generated/events";

export const reads: Reads = {
  async tenants() {
    const response = await fetch("/api/tenants").catch(() => null);
    return response?.ok ? { loaded: true, value: await response.json() } : { loaded: false };
  },
};

export const send: Send = async (event, arguments_) => {
  const response = await fetch(`/api/${event}`, { method: "POST", body: JSON.stringify(arguments_) });
  const body = await response.json();
  return response.ok ? { admitted: true, response: body } : { admitted: false, refusal: refusal(body.code, {}) };
};
