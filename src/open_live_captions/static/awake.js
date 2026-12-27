// Keeps the screen on while captions are in use. Browsers only offer this on
// localhost and https, and release it whenever the page is hidden.
export function keepAwake() {
  let active = true;
  let lock = null;

  async function acquire() {
    if (!active || document.visibilityState !== "visible") return;
    try {
      lock = await navigator.wakeLock?.request("screen");
    } catch {
      return; // refused, for example on low battery
    }
    if (!active) lock?.release();
  }

  document.addEventListener("visibilitychange", acquire);
  acquire();

  return function release() {
    active = false;
    document.removeEventListener("visibilitychange", acquire);
    lock?.release();
  };
}
