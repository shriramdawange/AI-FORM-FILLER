/** The API holds personal data, so other websites open in the same browser must not reach it. */
export function requestAllowed(host: string | null, origin: string | null, previewSuffix = ""): boolean {
  if (!host) return false;
  const name = host.replace(/:\d+$/, "");
  // Host check stops DNS-rebinding attacks.
  const hostOk = ["localhost", "127.0.0.1", "[::1]"].includes(name) || (!!previewSuffix && name.endsWith(previewSuffix));
  if (!hostOk) return false;
  if (!origin) return true; // same-origin GET or a local command-line tool
  if (origin.startsWith("chrome-extension://")) return true;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}
