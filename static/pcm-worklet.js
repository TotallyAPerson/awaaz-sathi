/* AudioWorklet: turns the microphone (or a demo clip) into 16 kHz, 16-bit mono PCM in 100 ms
   chunks, the format the Eidos live-call stream reads. Runs on the browser's audio thread. */
class Pcm16k extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;  // e.g. 48000 / 16000 = 3
    this.pos = 0;                     // fractional read position into the incoming audio
    this.carry = new Float32Array(0);
    this.out = new Int16Array(1600);  // 100 ms at 16 kHz
    this.n = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    // join the leftover sample(s) from the last block with this one
    const buf = new Float32Array(this.carry.length + ch.length);
    buf.set(this.carry); buf.set(ch, this.carry.length);
    let p = this.pos;
    while (p + 1 < buf.length) {
      const i = Math.floor(p), f = p - i;
      // linear interpolation, with a light average when downsampling to reduce aliasing
      let v = buf[i] * (1 - f) + buf[i + 1] * f;
      if (this.ratio >= 2 && i > 0) v = (v * 2 + buf[i - 1]) / 3;
      const s = Math.max(-1, Math.min(1, v));
      this.out[this.n++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (this.n === this.out.length) {
        this.port.postMessage(this.out.buffer, [this.out.buffer]);
        this.out = new Int16Array(1600); this.n = 0;
      }
      p += this.ratio;
    }
    const keep = Math.floor(p);
    this.carry = buf.slice(keep);
    this.pos = p - keep;
    return true;
  }
}
registerProcessor("pcm16k", Pcm16k);
