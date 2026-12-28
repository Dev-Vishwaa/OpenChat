// Average native-rate mono samples into 16 kHz signed PCM. Keep phase across blocks.
class LocalMicrophone extends AudioWorkletProcessor {
    constructor() {
        super();
        this.active = true;
        this.buffer = new Int16Array(2048);
        this.count = this.phase = this.sum = this.samples = 0;
        this.port.onmessage = () => {
            this.active = false;
            if (this.count) this.port.postMessage(this.buffer.slice(0, this.count).buffer);
            this.port.postMessage('flushed');
        };
    }
    process(inputs) {
        if (!this.active) return false;
        const data = inputs[0]?.[0];
        if (!data) return true;
        for (let i = 0; i < data.length; i++) {
            this.sum += data[i];
            this.samples++;
            this.phase += 16000;
            if (this.phase < sampleRate) continue;
            const v = Math.max(-1, Math.min(1, this.sum / this.samples));
            this.buffer[this.count++] = Math.round(v < 0 ? v * 32768 : v * 32767);
            this.phase -= sampleRate;
            this.samples = this.sum = 0;
            if (this.count === this.buffer.length) {
                this.port.postMessage(this.buffer.buffer);
                this.count = 0;
            }
        }
        return true;
    }
}
registerProcessor('openchat-microphone', LocalMicrophone);
