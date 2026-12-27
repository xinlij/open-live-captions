import { keepAwake } from "./awake.js";
import { startCapture } from "./capture.js";
import { addDisplayControls, CaptionView, key, socketUrl } from "./captions.js";
import { toText, toVtt } from "./export.js";

const $ = (selector) => document.querySelector(selector);
const toggle = $("#toggle");
const source = $("#source");
const level = $("#level");
const viewerLink = $("#viewer-link");

let capture = null;
let socket = null;
let allowSleep = () => {};

const view = new CaptionView({
  onStatus(state, detail) {
    if (state === "reconnecting") showError(detail);
    else if (state === "live") showError("");
  },
});
addDisplayControls(view);
if (!navigator.mediaDevices?.getDisplayMedia) {
  source.querySelector("[value=display]").remove(); // phones
}
view.connect();
loadConfig();

toggle.addEventListener("click", () => (capture ? stop() : start()));
$("#copy").addEventListener("click", copyLink);
$("#save-text").addEventListener("click", () => save("captions.txt", toText));
$("#save-vtt").addEventListener("click", () => save("captions.vtt", toVtt));

async function loadConfig() {
  const response = await fetch(`/api/host-config?key=${encodeURIComponent(key)}`);
  if (!response.ok) {
    toggle.disabled = true;
    showError("Open the full host link printed in the terminal.");
    return;
  }
  const config = await response.json();
  viewerLink.value =
    config.view_link ?? `${location.origin}/view?key=${config.view_key}`;
  $("#link-hint").hidden = config.view_link !== null;
  if (config.view_link) {
    offerQr($("#show-view-qr"), {
      page: "view",
      title: "Read live captions",
      note: "Scan this code with your phone's camera.",
      link: config.view_link,
    });
  }
  // A browser only gives a page the microphone over https.
  if (config.host_link?.startsWith("https:")) {
    offerQr($("#show-host-qr"), {
      page: "host",
      title: "Use a phone as the microphone",
      note: "Keep this code private. Anyone who scans it can control the captions.",
      link: config.host_link,
    });
  }
}

function offerQr(opener, { page, title, note, link }) {
  opener.hidden = false;
  opener.addEventListener("click", () => {
    $("#qr-title").textContent = title;
    $("#qr-note").textContent = note;
    $("#qr-link").textContent = link;
    $("#qr-image").src = `/api/qr/${page}.svg?key=${encodeURIComponent(key)}`;
    $("#qr-image").alt = `QR code: ${title}`;
    $("#qr").showModal();
  });
}

async function start() {
  showError("");
  toggle.disabled = true;
  try {
    capture = await startCapture(source.value, {
      onAudio(pcm, peak) {
        level.value = peak;
        if (socket?.readyState === WebSocket.OPEN) socket.send(pcm);
      },
      onEnded: stop,
    });
    socket = await openSocket();
    if (!capture) {
      // The audio source ended while the connection was opening.
      await stop();
      return;
    }
  } catch (error) {
    await stop();
    showError(describe(error));
    return;
  } finally {
    toggle.disabled = false;
  }
  allowSleep = keepAwake();
  toggle.textContent = "Stop captions";
  source.disabled = true;
}

async function stop() {
  const [oldCapture, oldSocket] = [capture, socket];
  capture = null;
  socket = null;
  level.value = 0;
  allowSleep();
  await oldCapture?.stop();
  if (oldSocket?.readyState === WebSocket.OPEN) {
    // The server closes the socket once the last words are captioned.
    toggle.disabled = true;
    toggle.textContent = "Finishing…";
    const closed = new Promise((resolve) =>
      oldSocket.addEventListener("close", resolve),
    );
    oldSocket.send(JSON.stringify({ type: "stop" }));
    await closed;
    toggle.disabled = false;
  }
  toggle.textContent = "Start captions";
  source.disabled = false;
}

function openSocket() {
  return new Promise((resolve, reject) => {
    const opening = new WebSocket(socketUrl("/ws/host"));
    opening.addEventListener("open", () => resolve(opening));
    opening.addEventListener("close", () => {
      reject(new Error("The server refused the audio. Is another host page running?"));
      if (socket === opening) {
        stop();
        showError("The connection to the caption server was lost. Captions stopped.");
      }
    });
  });
}

function describe(error) {
  if (error.name === "NotAllowedError") return "Audio access was not allowed.";
  if (error.name === "NotFoundError") return "No microphone was found.";
  return error.message;
}

async function copyLink() {
  const copy = $("#copy");
  try {
    await navigator.clipboard.writeText(viewerLink.value);
    copy.textContent = "Copied";
  } catch {
    viewerLink.select();
    copy.textContent = "Press Ctrl+C or ⌘C";
  }
  setTimeout(() => (copy.textContent = "Copy link"), 2000);
}

function save(filename, format) {
  const url = URL.createObjectURL(
    new Blob([format([...view.captions.values()])], { type: "text/plain" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function showError(message) {
  const error = $("#error");
  error.textContent = message;
  error.hidden = !message;
}
