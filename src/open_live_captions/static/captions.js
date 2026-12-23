// Caption display shared by the host and viewer pages.

const RECONNECT_MS = 1500;
const MAX_ANNOUNCED = 20;
const SIZES = [20, 24, 28, 34, 42, 52, 64, 80];
const THEMES = [
  ["dark", "White on black"],
  ["yellow", "Yellow on black"],
  ["light", "Black on white"],
];
const STATUS_TEXT = {
  idle: "Captions are stopped",
  connecting: "Starting captions…",
  live: "Live",
  reconnecting: "Speech recognition is offline. Retrying…",
  offline: "Connection lost. Reconnecting…",
  denied: "Cannot connect. Check the link, or ask the host for a new one.",
};

export const key = new URLSearchParams(location.search).get("key") ?? "";

export function socketUrl(path) {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${location.host}${path}?key=${encodeURIComponent(key)}`;
}

export class CaptionView {
  captions = new Map();
  #lines = new Map();
  #list = document.querySelector("#captions");
  #jump = document.querySelector("#jump");
  #announcer = document.querySelector("#announcer");
  #status = document.querySelector("#status");
  #following = true;
  #everConnected = false;

  constructor({ onStatus = () => {} } = {}) {
    this.onStatus = onStatus;
    this.#list.addEventListener("scroll", () => {
      const { scrollHeight, scrollTop, clientHeight } = this.#list;
      this.#following = scrollHeight - scrollTop - clientHeight < 40;
      this.#jump.hidden = this.#following;
    });
    this.#jump.addEventListener("click", () => {
      this.#following = true;
      this.scrollToLatest();
      this.#list.focus();
    });
    new ResizeObserver(() => this.scrollToLatest()).observe(this.#list);
  }

  connect() {
    const socket = new WebSocket(socketUrl("/ws/view"));
    let opened = false;
    socket.addEventListener("open", () => {
      opened = true;
      this.#everConnected = true;
    });
    socket.addEventListener("message", ({ data }) => this.#handle(JSON.parse(data)));
    socket.addEventListener("close", () => {
      // A browser reports a refused key and an unreachable server the same way.
      const denied = !opened && !this.#everConnected;
      this.#setStatus({ state: denied ? "denied" : "offline" });
      setTimeout(() => this.connect(), RECONNECT_MS);
    });
  }

  scrollToLatest() {
    if (this.#following) this.#list.scrollTop = this.#list.scrollHeight;
  }

  #handle(event) {
    if (event.type === "snapshot") {
      this.captions.clear();
      this.#lines.clear();
      this.#list.replaceChildren();
      event.captions.forEach((caption) => this.#show(caption));
      this.#setStatus(event.status);
    } else if (event.type === "caption") {
      this.#show(event);
      if (event.final) this.#announce(event.text);
    } else if (event.type === "remove") {
      this.captions.delete(event.id);
      this.#lines.get(event.id)?.remove();
      this.#lines.delete(event.id);
    } else if (event.type === "status") {
      this.#setStatus(event);
    }
    this.scrollToLatest();
  }

  #show(caption) {
    this.captions.set(caption.id, caption);
    let line = this.#lines.get(caption.id);
    if (!line) {
      line = document.createElement("p");
      this.#lines.set(caption.id, line);
      this.#list.append(line);
    }
    line.className = caption.kind;
    line.classList.toggle("partial", !caption.final);
    line.textContent = caption.text;
  }

  // Screen readers and braille displays get finished captions only. Reading
  // every revision of a partial would make them unusable.
  #announce(text) {
    const line = document.createElement("p");
    line.textContent = text;
    this.#announcer.append(line);
    while (this.#announcer.childElementCount > MAX_ANNOUNCED) {
      this.#announcer.firstElementChild.remove();
    }
  }

  #setStatus({ state, detail = "" }) {
    const text = STATUS_TEXT[state] ?? state;
    if (this.#status.textContent !== text) this.#status.textContent = text;
    this.#status.dataset.state = state;
    this.onStatus(state, detail);
  }
}

export function addDisplayControls(view) {
  const controls = document.querySelector("#display-controls");
  let size = SIZES.indexOf(Number(load("size")));
  if (size < 0) size = SIZES.indexOf(34);

  const smaller = button("A−", "Smaller text", () => setSize(size - 1));
  const larger = button("A+", "Larger text", () => setSize(size + 1));

  const theme = document.createElement("select");
  theme.setAttribute("aria-label", "Caption colors");
  theme.append(...THEMES.map(([value, label]) => new Option(label, value)));
  const saved = load("theme");
  theme.value = THEMES.some(([value]) => value === saved) ? saved : "dark";
  theme.addEventListener("change", applyTheme);

  controls.append(smaller, larger, theme);
  if (document.fullscreenEnabled) {
    controls.append(
      button("Full screen", null, () =>
        document.fullscreenElement
          ? document.exitFullscreen()
          : document.documentElement.requestFullscreen(),
      ),
    );
  }

  function setSize(next) {
    size = Math.min(Math.max(next, 0), SIZES.length - 1);
    smaller.disabled = size === 0;
    larger.disabled = size === SIZES.length - 1;
    document.documentElement.style.setProperty("--caption-size", `${SIZES[size]}px`);
    save("size", SIZES[size]);
    view.scrollToLatest();
  }

  function applyTheme() {
    document.documentElement.dataset.theme = theme.value;
    save("theme", theme.value);
  }

  setSize(size);
  applyTheme();
}

function button(text, label, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = text;
  if (label) element.setAttribute("aria-label", label);
  element.addEventListener("click", onClick);
  return element;
}

// Storage throws in some private browsing modes. Preferences are optional.
function load(name) {
  try {
    return localStorage.getItem(`captions.${name}`);
  } catch {
    return null;
  }
}

function save(name, value) {
  try {
    localStorage.setItem(`captions.${name}`, value);
  } catch {}
}
