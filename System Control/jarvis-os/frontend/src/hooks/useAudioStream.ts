import { useCallback, useEffect, useRef, useState } from "react";

const INPUT_TARGET_RATE = 16000;
const OUTPUT_SAMPLE_RATE = 24000;

// Inline AudioWorklet processor: speech-band noise gate + downsamples float32 audio to 16kHz 16-bit LE PCM
const WORKLET_CODE = `
class Pcm16kProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._buffer = [];
    this._chunkSize = 1600; // 100ms chunks at 16kHz
    this._ratio = sampleRate / 16000;
    this._pos = 0;
    this._gateFloor = 0.012;
    this._hangover = 0;
    this._noiseOpen = false;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0] || input[0].length === 0) {
      return true;
    }
    const channel = input[0];

    // Compute RMS energy for smooth live level & near-field noise gate
    let sumSq = 0;
    for (let i = 0; i < channel.length; i++) {
      sumSq += channel[i] * channel[i];
    }
    const rms = Math.sqrt(sumSq / channel.length);

    const openThresh = Math.max(0.022, this._gateFloor * 3.0);
    if (rms >= openThresh) {
      this._noiseOpen = true;
      this._hangover = 18; // ~50-60ms smooth tail so words never clip
    } else if (this._hangover > 0) {
      this._hangover -= 1;
    } else {
      this._noiseOpen = false;
      this._gateFloor = Math.min(0.04, this._gateFloor * 0.985 + rms * 0.015);
    }

    // Linear resampling to 16kHz (send muted zero samples when gate closed to block background chatter)
    let idx = this._pos;
    while (idx < channel.length) {
      const i0 = Math.floor(idx);
      const i1 = Math.min(channel.length - 1, i0 + 1);
      const frac = idx - i0;
      const sample = this._noiseOpen ? channel[i0] + (channel[i1] - channel[i0]) * frac : 0;
      const clamped = Math.max(-1, Math.min(1, sample));
      const int16 = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
      this._buffer.push(int16 | 0);
      idx += this._ratio;
    }
    this._pos = idx - channel.length;

    const reportedLevel = this._noiseOpen ? rms : 0;
    if (this._buffer.length >= this._chunkSize) {
      const out = new Int16Array(this._buffer.length);
      for (let i = 0; i < this._buffer.length; i++) {
        out[i] = this._buffer[i];
      }
      this._buffer = [];
      this.port.postMessage({ pcm: out.buffer, level: reportedLevel }, [out.buffer]);
    } else {
      this.port.postMessage({ level: reportedLevel });
    }
    return true;
  }
}
registerProcessor('pcm-16k-processor', Pcm16kProcessor);
`;

function downsampleFloat32ToInt16(
  input: Float32Array,
  sourceRate: number,
  targetRate: number
): Int16Array {
  if (sourceRate === targetRate) {
    const out = new Int16Array(input.length);
    for (let i = 0; i < input.length; i++) {
      const s = Math.max(-1, Math.min(1, input[i]));
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return out;
  }
  const ratio = sourceRate / targetRate;
  const outLength = Math.max(1, Math.floor(input.length / ratio));
  const out = new Int16Array(outLength);
  for (let i = 0; i < outLength; i++) {
    const pos = i * ratio;
    const i0 = Math.floor(pos);
    const i1 = Math.min(input.length - 1, i0 + 1);
    const frac = pos - i0;
    const sample = Math.max(-1, Math.min(1, input[i0] + (input[i1] - input[i0]) * frac));
    out[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
  }
  return out;
}

export interface UseAudioStreamResult {
  isCapturing: boolean;
  inputLevel: number;
  outputLevel: number;
  micError: string | null;
  startCapture: (onPcmChunk: (chunk: ArrayBuffer) => void) => Promise<boolean>;
  stopCapture: () => void;
  enqueuePcm24k: (buffer: ArrayBuffer) => void;
  interruptPlayback: () => void;
}

export function useAudioStream(): UseAudioStreamResult {
  const [isCapturing, setIsCapturing] = useState(false);
  const [inputLevel, setInputLevel] = useState(0);
  const [outputLevel, setOutputLevel] = useState(0);
  const [micError, setMicError] = useState<string | null>(null);

  // Mic capture refs
  const micStreamRef = useRef<MediaStream | null>(null);
  const micContextRef = useRef<AudioContext | null>(null);
  const micNodeRef = useRef<AudioNode | null>(null);
  const workletUrlRef = useRef<string | null>(null);
  const inputLevelSmoothRef = useRef(0);

  // Speaker playback refs (with odd-byte alignment guard & click-free jitter buffer)
  const playContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const nextPlayTimeRef = useRef(0);
  const leftoverByteRef = useRef<Uint8Array | null>(null);
  const activeSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());
  const rafRef = useRef<number | null>(null);

  const ensurePlaybackContext = useCallback(() => {
    if (!playContextRef.current) {
      const Ctx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new Ctx({ sampleRate: OUTPUT_SAMPLE_RATE });
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      analyser.connect(ctx.destination);
      playContextRef.current = ctx;
      analyserRef.current = analyser;
    }
    if (playContextRef.current.state === "suspended") {
      void playContextRef.current.resume();
    }
    return { ctx: playContextRef.current, analyser: analyserRef.current! };
  }, []);

  // Poll output analyser smoothly only while sources are playing
  const startOutputMeter = useCallback(() => {
    if (rafRef.current !== null) return;
    const data = new Uint8Array(64);
    const tick = () => {
      const analyser = analyserRef.current;
      if (!analyser || activeSourcesRef.current.size === 0) {
        setOutputLevel(0);
        rafRef.current = null;
        return;
      }
      analyser.getByteTimeDomainData(data);
      let sumSq = 0;
      for (let i = 0; i < data.length; i++) {
        const v = (data[i] - 128) / 128;
        sumSq += v * v;
      }
      const rms = Math.sqrt(sumSq / data.length);
      setOutputLevel(Math.min(1, rms * 3.2));
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
  }, []);

  const stopCapture = useCallback(() => {
    if (micNodeRef.current) {
      try {
        micNodeRef.current.disconnect();
      } catch {
        // ignore
      }
      micNodeRef.current = null;
    }
    if (micStreamRef.current) {
      for (const track of micStreamRef.current.getTracks()) {
        track.stop();
      }
      micStreamRef.current = null;
    }
    if (micContextRef.current) {
      void micContextRef.current.close().catch(() => undefined);
      micContextRef.current = null;
    }
    if (workletUrlRef.current) {
      URL.revokeObjectURL(workletUrlRef.current);
      workletUrlRef.current = null;
    }
    inputLevelSmoothRef.current = 0;
    setInputLevel(0);
    setIsCapturing(false);
  }, []);

  const startCapture = useCallback(
    async (onPcmChunk: (chunk: ArrayBuffer) => void): Promise<boolean> => {
      stopCapture();
      setMicError(null);

      // Unlock playback context in the same user gesture
      try {
        ensurePlaybackContext();
      } catch {
        // non-fatal
      }

      if (!navigator.mediaDevices?.getUserMedia) {
        setMicError("Microphone access is not available in this browser context.");
        return false;
      }

      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
            channelCount: 1,
          },
        });
        micStreamRef.current = stream;

        const Ctx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        const ctx = new Ctx();
        micContextRef.current = ctx;
        if (ctx.state === "suspended") {
          await ctx.resume();
        }

        const source = ctx.createMediaStreamSource(stream);
        // Hardware-light speech-band filter: strips fan/AC rumble (<100Hz) and hiss (>7.4kHz)
        const hp = ctx.createBiquadFilter();
        hp.type = "highpass";
        hp.frequency.value = 100;
        hp.Q.value = 0.7;
        const lp = ctx.createBiquadFilter();
        lp.type = "lowpass";
        lp.frequency.value = 7400;
        lp.Q.value = 0.7;
        source.connect(hp);
        hp.connect(lp);

        const pushLevel = (rms: number) => {
          const scaled = Math.min(1, rms * 5.0);
          inputLevelSmoothRef.current = inputLevelSmoothRef.current * 0.65 + scaled * 0.35;
          setInputLevel(inputLevelSmoothRef.current);
        };

        if (ctx.audioWorklet) {
          const blob = new Blob([WORKLET_CODE], { type: "application/javascript" });
          const url = URL.createObjectURL(blob);
          workletUrlRef.current = url;
          await ctx.audioWorklet.addModule(url);

          const workletNode = new AudioWorkletNode(ctx, "pcm-16k-processor");
          workletNode.port.onmessage = (ev: MessageEvent<{ pcm?: ArrayBuffer; level?: number }>) => {
            if (typeof ev.data.level === "number") {
              pushLevel(ev.data.level);
            }
            if (ev.data.pcm) {
              onPcmChunk(ev.data.pcm);
            }
          };
          // Connect silently to keep audio graph active without mic loopback
          const muteGain = ctx.createGain();
          muteGain.gain.value = 0;
          lp.connect(workletNode);
          workletNode.connect(muteGain);
          muteGain.connect(ctx.destination);
          micNodeRef.current = workletNode;
        } else {
          // Legacy fallback for older WebViews
          const proc = ctx.createScriptProcessor(4096, 1, 1);
          proc.onaudioprocess = (ev) => {
            const input = ev.inputBuffer.getChannelData(0);
            let sumSq = 0;
            for (let i = 0; i < input.length; i++) {
              sumSq += input[i] * input[i];
            }
            const rms = Math.sqrt(sumSq / input.length);
            pushLevel(rms >= 0.022 ? rms : 0);
            const int16 = downsampleFloat32ToInt16(input, ctx.sampleRate, INPUT_TARGET_RATE);
            onPcmChunk(int16.buffer.slice(0) as ArrayBuffer);
          };
          const muteGain = ctx.createGain();
          muteGain.gain.value = 0;
          lp.connect(proc);
          proc.connect(muteGain);
          muteGain.connect(ctx.destination);
          micNodeRef.current = proc;
        }

        setIsCapturing(true);
        return true;
      } catch (err) {
        const msg =
          err instanceof Error ? err.message : "Could not access the microphone. Check browser permissions.";
        setMicError(msg);
        stopCapture();
        return false;
      }
    },
    [ensurePlaybackContext, stopCapture]
  );

  const enqueuePcm24k = useCallback(
    (buffer: ArrayBuffer) => {
      if (!buffer || buffer.byteLength === 0) return;
      try {
        // Carry over any stray trailing byte so Int16 samples never shift into loud buzzing/static
        const incoming = new Uint8Array(buffer);
        const carry = leftoverByteRef.current;
        let combined: Uint8Array;
        if (carry && carry.length > 0) {
          combined = new Uint8Array(carry.length + incoming.length);
          combined.set(carry, 0);
          combined.set(incoming, carry.length);
        } else {
          combined = incoming;
        }
        const evenLen = combined.length & ~1;
        if (evenLen < combined.length) {
          leftoverByteRef.current = combined.slice(evenLen);
        } else {
          leftoverByteRef.current = null;
        }
        if (evenLen < 2) return;

        const { ctx, analyser } = ensurePlaybackContext();
        const aligned = combined.slice(0, evenLen);
        const view = new DataView(aligned.buffer, aligned.byteOffset, aligned.byteLength);
        const sampleCount = evenLen / 2;
        const float32 = new Float32Array(sampleCount);
        for (let i = 0; i < sampleCount; i++) {
          const s = view.getInt16(i * 2, true) / 32768.0;
          float32[i] = Math.max(-0.92, Math.min(0.92, s));
        }

        const now = ctx.currentTime;
        const resumingFromGap = nextPlayTimeRef.current <= now + 0.005;
        // Apply 3ms click-free fade-in when starting after a gap
        if (resumingFromGap) {
          const fade = Math.min(72, Math.floor(sampleCount / 4));
          for (let i = 0; i < fade; i++) {
            float32[i] *= i / fade;
          }
        }

        const audioBuf = ctx.createBuffer(1, sampleCount, OUTPUT_SAMPLE_RATE);
        audioBuf.copyToChannel(float32, 0);

        const src = ctx.createBufferSource();
        src.buffer = audioBuf;
        src.connect(analyser);

        // Smooth 95ms jitter cushion prevents choppy/crackling underruns
        const startAt = resumingFromGap ? now + 0.095 : nextPlayTimeRef.current;
        nextPlayTimeRef.current = startAt + audioBuf.duration;

        activeSourcesRef.current.add(src);
        src.onended = () => {
          activeSourcesRef.current.delete(src);
          if (activeSourcesRef.current.size === 0) {
            setOutputLevel(0);
          }
        };
        src.start(startAt);
        startOutputMeter();
      } catch {
        // ignore audio decode glitches on abrupt stop
      }
    },
    [ensurePlaybackContext, startOutputMeter]
  );

  const interruptPlayback = useCallback(() => {
    for (const src of activeSourcesRef.current) {
      try {
        src.onended = null;
        src.stop();
        src.disconnect();
      } catch {
        // already stopped
      }
    }
    activeSourcesRef.current.clear();
    leftoverByteRef.current = null;
    if (playContextRef.current) {
      nextPlayTimeRef.current = playContextRef.current.currentTime;
    } else {
      nextPlayTimeRef.current = 0;
    }
    setOutputLevel(0);
  }, []);

  useEffect(() => {
    return () => {
      stopCapture();
      interruptPlayback();
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
      }
      if (playContextRef.current) {
        void playContextRef.current.close().catch(() => undefined);
      }
    };
  }, [interruptPlayback, stopCapture]);

  return {
    isCapturing,
    inputLevel,
    outputLevel,
    micError,
    startCapture,
    stopCapture,
    enqueuePcm24k,
    interruptPlayback,
  };
}
