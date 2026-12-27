# Open Live Captions

**Live captions for the whole room, running on your own hardware.**

![Viewer page showing sample captions in large white text on black, with controls for text size, colors and full screen](docs/viewer.jpg)

*The viewer page, with sample captions.*

One computer listens. Everyone else opens a link on their phone or laptop and
reads along. There is nothing to install for viewers and no cloud service
involved: speech recognition runs on your own GPU through
[SGLang-Omni](https://github.com/sgl-project/sglang-omni).

**Status:** v0.1, in active development. Next up: benchmarks with Qwen3-ASR on a
24 GB consumer GPU. See the [roadmap](#roadmap).

## Why

People who are deaf or hard of hearing need captions to follow a class, a
meeting or a talk. Professional captioning is usually paid by the hour, and many
automatic services send everyone's voice to the cloud. Neither works for every
school or nonprofit.

Open speech models now fit on a single consumer GPU. Open Live Captions turns
one into a captioning system that a school, library or community group can own
and run itself.

## Features

- **Real-time:** captions appear while people speak and are corrected as more is
  heard.
- **Shared:** one link or QR code serves the whole room, on any device with a
  modern browser.
- **Private:** audio stays on your own machines, and the caption server never
  writes it to disk.
- **Readable:** adjustable text size, three high-contrast color themes and full
  screen.
- **Accessible:** finished captions are exposed to screen readers and braille
  displays.
- **Resilient:** reconnects by itself, and marks any gap so readers know speech
  is missing.
- **Flexible:** captions a microphone, a browser tab or system audio, and exports
  plain text or WebVTT subtitles.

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
audio source and press **Start captions**. To let everyone else on the network
read along, press **Show QR code** or send them the **viewer link**.

Browsers only allow microphone access on `localhost` or `https`. If the GPU is
in another machine, run the caption server on the computer with the microphone
and forward the speech server's port to it:

```bash
ssh -L 8000:localhost:8000 your-gpu-machine
```

`open-live-captions --help` lists the other options.

### Use HTTPS, or a phone as the microphone

If you have a certificate for the computer's name, use it. Browsers trust it
without a warning, so this is the best choice for an audience:

```bash
open-live-captions --host 0.0.0.0 --tls-cert cert.pem --tls-key key.pem --public-url https://captions.example.org:8080
```

To try it without one, `--https` creates a temporary self-signed certificate:

```bash
open-live-captions --host 0.0.0.0 --https
```

Browsers warn about a self-signed certificate. Compare its fingerprint with the
one printed in the terminal before you continue.

With HTTPS on, the host page offers **Use a phone as the microphone**. Scan that
code with the phone that should listen, and keep it private: it gives control of
the captions. HTTPS also lets phones keep their screens on while captions run.

## Privacy and security

- Audio goes from the host page to the caption server to your SGLang-Omni
  server, and nowhere else.
- The transcript stays in memory and is gone when the caption server stops.
- The host and viewer links carry separate keys, renewed on every start. A viewer
  link can only read captions.
- Pages are served over plain HTTP unless you turn on
  [HTTPS](#use-https-or-a-phone-as-the-microphone). Do that on networks you do not
  control.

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

No GPU is needed to work on the interface: `python tests/fake_asr.py` stands in
for SGLang-Omni and plays scripted captions.

## Roadmap

- [x] Streaming captions through SGLang-Omni's realtime API
- [x] Shared viewer page with accessible display options
- [x] Benchmark tool for delay and word error rate
- [x] QR code for viewers
- [x] Built-in HTTPS, and a phone as the microphone
- [ ] Published benchmarks with Qwen3-ASR on a 24 GB consumer GPU
- [ ] User testing with Deaf and hard of hearing people
- [ ] Custom vocabulary for names and technical terms
- [ ] Speaker labels

## Contributing

Issues and pull requests are welcome. If you rely on captions, or run events for
people who do, your feedback is especially valuable.

## Responsible use

Tell people when they are being captioned; some places require their consent.
Automatic captions complement professional captioners (CART) and sign language
interpreters, and do not replace them where someone needs one.

## Related projects

- [SGLang-Omni](https://github.com/sgl-project/sglang-omni): the speech serving
  framework this project runs on.
- [Voxt](https://github.com/sgl-project/sglang-omni/tree/main/Voxt): voice input
  and personal captions on a Mac.

## License

[Apache License 2.0](LICENSE)
