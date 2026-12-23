export function toText(captions) {
  return captions
    .map(({ kind, text }) => (kind === "notice" ? `[${text}]` : text))
    .join("\n")
    .concat("\n");
}

export function toVtt(captions) {
  const cues = captions
    .filter(({ kind }) => kind === "speech")
    .map(
      ({ start_ms, end_ms, text }) =>
        `${timestamp(start_ms)} --> ${timestamp(end_ms)}\n${escapeCue(text)}\n`,
    );
  return ["WEBVTT\n", ...cues].join("\n");
}

function timestamp(ms) {
  const pad = (value, width = 2) => String(Math.floor(value)).padStart(width, "0");
  return `${pad(ms / 3600000)}:${pad((ms / 60000) % 60)}:${pad((ms / 1000) % 60)}.${pad(ms % 1000, 3)}`;
}

function escapeCue(text) {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}
