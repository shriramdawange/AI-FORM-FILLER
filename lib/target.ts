/** Government hosts are refused everywhere. Only local practice pages are allowed. */
const BLOCKED = /mahadbt|(^|\.)gov(\.[a-z]{2})?$|(^|\.)nic\.in$/i;
const LOCAL = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function targetAllowed(pageUrl: string, selfHost?: string): boolean {
  try {
    const url = new URL(pageUrl);
    const host = url.hostname.replace(/\.$/, "");
    if (!/^https?:$/.test(url.protocol) || BLOCKED.test(host)) return false;
    return LOCAL.has(host) || url.host === selfHost; // selfHost = the built-in demo page
  } catch {
    return false;
  }
}
