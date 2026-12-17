/** Where to go after signing in: the page that was asked for, when it is a page of THIS site, else Overview.
 *  The value comes from the address bar, so it is resolved the way a browser resolves it: "//evil.example", "/\\evil.example",
 *  "/\t/evil.example" and "/.//evil.example" all leave the site. */
export function nextPath(search: string): string {
  const raw = new URLSearchParams(search).get("next") ?? "";
  if (!raw.startsWith("/")) return "/";
  const here = "http://site.invalid";
  let u: URL;
  try { u = new URL(raw, here); } catch { return "/"; }
  if (u.origin !== here || u.pathname.startsWith("//") || u.pathname === "/login" || u.pathname.startsWith("/api/")) return "/";
  return u.pathname + u.search + u.hash;
}

/** What a failed sign-in means. "Incorrect password" was shown for all of them, so a reader locked out for ten minutes, or
 *  offline, kept retyping a right password. `status` is null when the request never reached the site. */
export function signInError(status: number | null): string {
  if (status === 401) return "Incorrect password";
  if (status === 429) return "Too many wrong attempts from here. Wait 10 minutes, then try again.";
  if (status === null) return "The site could not be reached. Check the connection and try again.";
  return `The site could not check the password just now (HTTP ${status}). Try again in a minute.`;
}
