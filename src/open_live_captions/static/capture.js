// Microphone or tab audio as mono 16 kHz PCM16, in 100 ms packets.

const TARGET_RATE = 16000;

export async function startCapture(source, { onAudio, onEnded }) {
  if (!navigator.mediaDevices || !window.AudioWorkletNode) {
    throw new Error("Audio capture needs a localhost or https address.");
  }
  const stream =
    source === "display" ? await openDisplayAudio() : await openMicrophone();
  let context;
  try {
    let input;
    ({ context, input } = openContext(stream));
    await context.audioWorklet.addModule("/static/pcm-worklet.js");
    const worklet = new AudioWorkletNode(context, "pcm16", {
      numberOfOutputs: 0,
      channelCount: 1,
      channelCountMode: "explicit",
      processorOptions: { targetRate: TARGET_RATE },
    });
    worklet.port.onmessage = ({ data }) => onAudio(data.pcm, data.peak);
    input.connect(worklet);
    await context.resume();
  } catch (error) {
    await release();
    throw error;
  }
  // Fires when a microphone is unplugged or the user ends screen sharing.
  stream.getAudioTracks()[0].addEventListener("ended", onEnded);

  async function release() {
    stream.getTracks().forEach((track) => track.stop());
    if (context && context.state !== "closed") await context.close();
  }

  return { stop: release };
}

function openMicrophone() {
  return navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, noiseSuppression: true, autoGainControl: true },
  });
}

async function openDisplayAudio() {
  const stream = await navigator.mediaDevices.getDisplayMedia({
    video: true, // browsers do not offer audio on its own
    audio: { suppressLocalAudioPlayback: false },
    systemAudio: "include",
  });
  if (stream.getAudioTracks().length === 0) {
    stream.getTracks().forEach((track) => track.stop());
    throw new Error("No audio was shared. Turn on audio sharing in the browser's dialog.");
  }
  return stream;
}

function openContext(stream) {
  // The browser's resampler is better than ours, but Firefox cannot connect a
  // stream to a context that runs at another rate.
  let context = new AudioContext({ sampleRate: TARGET_RATE });
  try {
    return { context, input: context.createMediaStreamSource(stream) };
  } catch {
    context.close();
    context = new AudioContext();
    return { context, input: context.createMediaStreamSource(stream) };
  }
}
