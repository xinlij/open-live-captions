# Open Live Captions

Self-hosted live captions for classrooms, meetings and events. One computer
listens. Everyone else opens a link on their phone or laptop and reads along.

Speech recognition runs on your own GPU through
[SGLang-Omni](https://github.com/sgl-project/sglang-omni), so no audio goes to
a cloud service.

**Status: early development.** It has not been run with a real speech model on a
GPU yet. Accuracy and delay have not been measured, and Deaf and hard of hearing
people have not evaluated it.

> Automatic captions make mistakes. They do not replace a professional
> captioner (CART) or a sign language interpreter where someone needs one.

## Why

Live captions help people who are deaf or hard of hearing follow a class or a
talk, but a school or a small nonprofit may not be able to pay for a captioning
service or send recordings of people to one. This project aims to provide
captions that such a group can run itself, on a single consumer GPU.

If you want captions on your own Mac, for yourself, look at
[Voxt](https://github.com/sgl-project/sglang-omni/tree/main/Voxt) first. This
project is about sharing captions with a room.

## Features

- Captions appear while people speak and are corrected as more is heard.
- Any number of viewers, with nothing to install.
- Adjustable text size, three high-contrast color themes, and full screen.
- Finished captions are announced to screen readers and braille displays.
- Lost recognition is shown in the captions, so readers know speech is missing.
- Microphone, browser tab or system audio as the source.
- Export as plain text or WebVTT subtitles.

## Quick start

### 1. Start speech recognition

On a machine with an NVIDIA GPU,
[install SGLang-Omni](https://sgl-project.github.io/sglang-omni/get_started/installation.html),
then start Qwen3-ASR with its realtime endpoint. This uses SGLang-Omni's profile
for a 24 GB RTX 4090. Run it from a checkout of that repository:

```bash
sgl-omni serve --config examples/configs/qwen3_asr_rtx4090.yaml --enable-realtime --port 8000
```

### 2. Start the caption server

This needs Python 3.11 or newer, and no GPU:

```bash
git clone https://github.com/xinlij/open-live-captions.git
cd open-live-captions
pip install .
open-live-captions --language English --host 0.0.0.0
```

It prints two links. Open the **host page** on the same computer, choose the
audio source and press **Start captions**. Give the **viewer link** to everyone
else on the network.

Browsers only allow microphone access on `localhost` or `https`. If the GPU is
in another machine, run the caption server on the computer with the microphone
and forward the speech server's port to it:

```bash
ssh -L 8000:localhost:8000 your-gpu-machine
```

`open-live-captions --help` lists the other options.

## Privacy

- Audio goes from the host page to the caption server to your SGLang-Omni
  server. The caption server never writes it to disk.
- The transcript stays in memory until the caption server stops.
- Anyone with the viewer link can read the captions. Only the host link can send
  audio. Both links change every time the server starts.
- Traffic on the local network is not encrypted. Put the server behind an HTTPS
  proxy if the network is not trusted, and pass its address with `--public-url`.
- Tell people when they are being captioned. Some places require their consent.

## Measuring delay and accuracy

The benchmark streams a recording at speaking speed. It reports how long
captions take to appear after the words were spoken, and the word error rate if
you have a correct transcript:

```bash
open-live-captions-bench talk.wav --reference talk.txt --language English
```

The recording must be mono, 16-bit, 16 kHz WAV.

## How it works

```
host page ──PCM audio──▶ caption server ──▶ SGLang-Omni /v1/realtime
                              │  ◀── partial and final segments ──┘
                              └──captions──▶ viewer pages
```

Each caption starts as a partial that later updates replace. It becomes final
after a pause. If the connection to SGLang-Omni drops, the server reconnects,
marks the gap, and skips the audio it missed instead of showing late captions.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e . pytest pytest-asyncio ruff
pytest
```

To work on the pages without a GPU, run `python tests/fake_asr.py` in place of
SGLang-Omni. Its captions are scripted, not recognized speech.

## Roadmap

- [ ] Run end to end with Qwen3-ASR on a 24 GB consumer GPU
- [ ] Publish delay, memory use and word error rate, with steps to reproduce them
- [ ] Try it with Deaf and hard of hearing people, and act on what they say
- [ ] Custom vocabulary for names and technical terms
- [ ] HTTPS without a separate proxy
- [ ] Speaker labels

Reports from people who rely on captions are especially welcome. Please open an
issue.

## License

[Apache License 2.0](LICENSE)
