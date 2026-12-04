// AudioContext resamples microphone input to 16 kHz. Send 40 ms mono frames.
class VoiceCapture extends AudioWorkletProcessor {
  constructor() { super(); this.samples = new Int16Array(640); this.offset = 0; }
  process(inputs) {
    const mono = inputs[0][0];
    if (mono) for (const value of mono) {
      this.samples[this.offset++] = Math.max(-1,Math.min(1,value))*32767;
      if (this.offset === this.samples.length) {
        this.port.postMessage(this.samples,[this.samples.buffer]);
        this.samples = new Int16Array(640);
        this.offset = 0;
      }
    }
    return true;
  }
}
registerProcessor('watch-voice-capture',VoiceCapture);
