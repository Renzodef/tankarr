// OpenID Connect sign-in leaves the app and the server sends the browser back to "/".
// The part after "#" never reaches the server, so a deep link such as #/reader/<id>?page=12
// would be lost. Remember it in this tab before leaving and put it back once signed in.

const KEY = "tankarr:return-hash";
const MAX_LENGTH = 1024;
// An in-app route only: "#/", then path and query characters. Nothing that could carry markup or a scheme.
const ROUTE = /^#\/[A-Za-z0-9\-._~%!$&'()*+,;=:@/?]+$/;

function storage(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function rememberLocation(hash: string = window.location.hash): void {
  const store = storage();
  if (!store || hash.length > MAX_LENGTH || !ROUTE.test(hash)) return;
  try {
    store.setItem(KEY, hash);
  } catch {
    // Storage full or blocked: the link is simply not restored.
  }
}

/** Put a remembered route back when the page was opened without one. Returns true when it did. */
export function restoreLocation(): boolean {
  const store = storage();
  if (!store) return false;
  let saved: string | null = null;
  try {
    saved = store.getItem(KEY);
    store.removeItem(KEY);
  } catch {
    return false;
  }
  const current = window.location.hash;
  if (!saved || saved.length > MAX_LENGTH || !ROUTE.test(saved)) return false;
  if (current !== "" && current !== "#" && current !== "#/") return false;
  window.history.replaceState(null, "", saved);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  return true;
}
