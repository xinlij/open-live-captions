// Converts float audio to PCM16 at the target rate. When the context already
// runs at that rate, each output sample is exactly one input sample.
class Pcm16Processor extends AudioWorkletProcessor {
  constructor({ processorOptions }) {
    super();
    this.step = processorOptions.targetRate / sampleRate;
    this.packet = new Int16Array(processorOptions.targetRate / 10);
    this.length = 0;
    this.peak = 0;
    this.phase = 0;
    this.sum = 0;
    this.count = 0;
  }

  process([input]) {
    const samples = input[0];
    if (!samples) return true;
    for (const sample of samples) {
      // Averaging the input samples behind each output sample limits aliasing.
      this.sum += sample;
      this.count += 1;
      this.phase += this.step;
      if (this.phase >= 1 - 1e-9) {
        this.push(this.sum / this.count);
        this.phase -= 1;
        this.sum = 0;
        this.count = 0;
      }
    }
    return true;
  }

  push(sample) {
    const clipped = Math.max(-1, Math.min(1, sample));
    this.packet[this.length++] = Math.round(clipped * 32767);
    this.peak = Math.max(this.peak, Math.abs(clipped));
    if (this.length === this.packet.length) {
      const pcm = this.packet.slice().buffer;
      this.port.postMessage({ pcm, peak: this.peak }, [pcm]);
      this.length = 0;
      this.peak = 0;
    }
  }
}

registerProcessor("pcm16", Pcm16Processor);
