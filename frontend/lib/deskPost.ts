/** Send a desk entry. `ok` only when the API itself says what it did: an HTTP 200 alone is not proof (the login page answers 200
 *  too, and the form then announced "recorded" for a figure nobody had stored). */
export type DeskAnswer = { ok: true; action: string } | { ok: false; text: string };

export async function deskPost(path: string, body: unknown): Promise<DeskAnswer> {
  let res: Response;
  try {
    res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch (e) {
    // The request may have arrived before the line dropped. Sending it again is safe: the same entry is corrected, not doubled.
    return { ok: false, text: `No answer came back (${(e as Error).message}), so it is not known whether this was stored. Reload the page to see, or send it again: the same entry is corrected, never doubled.` };
  }
  const j = await res.json().catch(() => null);
  if (res.status === 401 || (res.redirected && new URL(res.url).pathname === "/login")) {
    return { ok: false, text: "Your session has expired. Sign in again; nothing was stored." };
  }
  if (res.ok && j?.ok === true && typeof j.action === "string") return { ok: true, action: j.action };
  // The API's own message names the field that is wrong; show it rather than a generic failure.
  const detail = typeof j?.detail === "string" ? j.detail
    : Array.isArray(j?.detail) ? j.detail.map((d: { msg?: string }) => d.msg).join("; ")
    : j?.error ?? (res.ok ? "The answer did not confirm the entry. Reload the page to see whether it is listed." : `HTTP ${res.status}`);
  return { ok: false, text: detail };
}
