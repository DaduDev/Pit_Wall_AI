import { useCallback, useEffect, useRef, useState } from 'react';
import { apiUrl, getAccessToken } from '../services/api';

const RADIO_STORAGE_KEY = 'pitwall_auto_radio';

function stripMarkdownForSpeech(raw: string): string {
  return (raw || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\[([^\]]+)\]\([^\)]+\)/g, '$1')
    .replace(/https?:\/\/\S+/g, ' ')
    .replace(/[*_~>#|]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function playRadioChirp(kind: 'start' | 'stop'): void {
  try {
    const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(kind === 'start' ? 1150 : 780, ctx.currentTime);
    gain.gain.setValueAtTime(0.035, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.08);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.085);
    osc.onended = () => {
      void ctx.close().catch(() => {});
    };
  } catch {
    // Ignore browsers blocking AudioContext
  }
}

interface UseVoiceRadioOptions {
  onTranscriptReady: (text: string) => void;
}

export function useVoiceRadio({ onTranscriptReady }: UseVoiceRadioOptions) {
  const [isRecording, setIsRecording] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [interimTranscript, setInterimTranscript] = useState('');
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [speakingMessageId, setSpeakingMessageId] = useState<string | null>(null);
  const [autoRadio, setAutoRadio] = useState<boolean>(() => {
    try {
      return localStorage.getItem(RADIO_STORAGE_KEY) === 'true';
    } catch {
      return false;
    }
  });
  const autoRadioRef = useRef<boolean>(autoRadio);

  const recognitionRef = useRef<any>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const synthAbortRef = useRef<AbortController | null>(null);
  const speakGenRef = useRef(0);
  const speakingMsgIdRef = useRef<string | null>(null);

  const onTranscriptRef = useRef(onTranscriptReady);
  onTranscriptRef.current = onTranscriptReady;

  const stopMediaStream = useCallback(() => {
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
  }, []);

  const stopRecording = useCallback(() => {
    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch {
        // Ignore
      }
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      try {
        mediaRecorderRef.current.stop();
      } catch {
        // Ignore
      }
    }
    setIsRecording(false);
  }, []);

  const stopSpeaking = useCallback(() => {
    speakGenRef.current += 1;
    if (synthAbortRef.current) {
      try {
        synthAbortRef.current.abort();
      } catch {
        // Ignore
      }
      synthAbortRef.current = null;
    }
    if (audioRef.current) {
      const el = audioRef.current;
      // Detach handlers BEFORE clearing src so browsers never fire onerror -> fallback TTS
      el.onended = null;
      el.onerror = null;
      try {
        el.pause();
        el.removeAttribute('src');
        el.load();
      } catch {
        // Ignore
      }
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // Ignore
      }
    }
    speakingMsgIdRef.current = null;
    setSpeakingMessageId(null);
  }, []);

  useEffect(() => {
    return () => {
      stopRecording();
      stopMediaStream();
      stopSpeaking();
    };
  }, [stopRecording, stopMediaStream, stopSpeaking]);

  const toggleAutoRadio = useCallback((): boolean => {
    const nextVal = !autoRadioRef.current;
    autoRadioRef.current = nextVal;
    setAutoRadio(nextVal);
    try {
      localStorage.setItem(RADIO_STORAGE_KEY, String(nextVal));
    } catch {
      // Ignore storage errors
    }
    if (!nextVal) {
      stopSpeaking();
    }
    return nextVal;
  }, [stopSpeaking]);

  const transcribeAudioBlob = useCallback(async (blob: Blob, mimeType: string) => {
    if (!blob || blob.size < 256) {
      setVoiceError('No audio captured. Speak clearly before clicking stop.');
      return;
    }
    setIsTranscribing(true);
    setVoiceError(null);
    try {
      const accessToken = await getAccessToken();
      if (!accessToken) {
        setVoiceError('Please sign in to use Pit-Wall Voice Radio.');
        return;
      }
      const ext = mimeType.includes('ogg') ? 'ogg' : mimeType.includes('mp4') ? 'mp4' : 'webm';
      const form = new FormData();
      form.append('file', blob, `pitwall_radio.${ext}`);

      const res = await fetch(apiUrl('/api/voice/transcribe'), {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}` },
        body: form,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Transcription failed (HTTP ${res.status})`);
      }
      const payload = await res.json();
      const text = String(payload?.text || '').trim();
      if (!text) {
        setVoiceError('Could not catch speech clearly. Please try speaking again.');
        return;
      }
      onTranscriptRef.current(text);
    } catch (err: any) {
      setVoiceError(err?.message || 'Voice transcription failed. Try again.');
    } finally {
      setIsTranscribing(false);
    }
  }, []);

  const startMediaRecorderSTT = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setVoiceError('Microphone capture is not supported in this browser.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;
      chunksRef.current = [];
      const preferredMime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'].find(
        (m) => MediaRecorder.isTypeSupported(m)
      );
      const recorder = preferredMime
        ? new MediaRecorder(stream, { mimeType: preferredMime })
        : new MediaRecorder(stream);

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          chunksRef.current.push(ev.data);
        }
      };
      recorder.onstop = () => {
        playRadioChirp('stop');
        const mime = recorder.mimeType || 'audio/webm';
        const blob = new Blob(chunksRef.current, { type: mime });
        chunksRef.current = [];
        stopMediaStream();
        mediaRecorderRef.current = null;
        setIsRecording(false);
        void transcribeAudioBlob(blob, mime);
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setIsRecording(true);
      setInterimTranscript('');
      setVoiceError(null);
      playRadioChirp('start');
    } catch (err: any) {
      stopMediaStream();
      setIsRecording(false);
      setVoiceError(
        err?.name === 'NotAllowedError'
          ? 'Microphone permission denied. Allow microphone access in browser settings.'
          : 'Could not access microphone.'
      );
    }
  }, [stopMediaStream, transcribeAudioBlob]);

  const startRecording = useCallback(async () => {
    setVoiceError(null);
    setInterimTranscript('');

    const win = window as any;
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;

    // Brave blocks Google's Web Speech service; use MediaRecorder + backend Whisper directly.
    let isBrave = false;
    try {
      if (win.navigator?.brave && typeof win.navigator.brave.isBrave === 'function') {
        isBrave = await win.navigator.brave.isBrave();
      }
    } catch {
      isBrave = false;
    }

    if (!SpeechRec || isBrave) {
      await startMediaRecorderSTT();
      return;
    }

    try {
      const rec = new SpeechRec();
      rec.lang = 'en-US';
      rec.interimResults = true;
      // Keep listening across natural breathing pauses until the user clicks Stop
      rec.continuous = true;

      let finalTranscript = '';
      let latestTranscript = '';
      let switchedToFallback = false;

      rec.onstart = () => {
        setIsRecording(true);
        playRadioChirp('start');
      };

      rec.onresult = (event: any) => {
        let interim = '';
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const seg = event.results[i][0]?.transcript || '';
          if (event.results[i].isFinal) {
            finalTranscript += seg + ' ';
          } else {
            interim += seg;
          }
        }
        latestTranscript = (finalTranscript + interim).trim();
        setInterimTranscript(latestTranscript);
      };

      rec.onerror = (event: any) => {
        const code = String(event?.error || '');
        if ((code === 'network' || code === 'service-not-allowed') && !switchedToFallback) {
          switchedToFallback = true;
          recognitionRef.current = null;
          setIsRecording(false);
          setInterimTranscript('');
          void startMediaRecorderSTT();
          return;
        }
        setIsRecording(false);
        setInterimTranscript('');
        if (code !== 'aborted' && code !== 'no-speech') {
          setVoiceError(
            code === 'not-allowed'
              ? 'Microphone permission denied. Allow microphone access in browser settings.'
              : `Speech recognition unavailable (${code || 'error'}).`
          );
        }
      };

      rec.onend = () => {
        if (switchedToFallback) return;
        recognitionRef.current = null;
        setIsRecording(false);
        playRadioChirp('stop');
        const cleaned = (finalTranscript.trim() || latestTranscript).trim();
        setInterimTranscript('');
        if (cleaned) {
          onTranscriptRef.current(cleaned);
        }
      };

      recognitionRef.current = rec;
      rec.start();
    } catch {
      await startMediaRecorderSTT();
    }
  }, [startMediaRecorderSTT]);

  const toggleRecording = useCallback(() => {
    if (isTranscribing) return;
    if (isRecording) {
      stopRecording();
    } else {
      void startRecording();
    }
  }, [isRecording, isTranscribing, startRecording, stopRecording]);

  const speakWithBrowserFallback = useCallback(
    (messageId: string, cleanText: string, expectedGen: number) => {
      if (speakGenRef.current !== expectedGen) return;
      if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
        speakingMsgIdRef.current = null;
        setSpeakingMessageId(null);
        return;
      }
      try {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(cleanText);
        const voices = window.speechSynthesis.getVoices();
        const preferred =
          voices.find((v) => v.lang.startsWith('en-GB') && /ryan|daniel|george|male/i.test(v.name)) ||
          voices.find((v) => v.lang.startsWith('en-GB')) ||
          voices.find((v) => v.lang.startsWith('en'));
        if (preferred) utter.voice = preferred;
        utter.rate = 1.04;
        utter.pitch = 0.96;
        utter.onend = () => {
          if (speakGenRef.current === expectedGen) {
            speakingMsgIdRef.current = null;
            setSpeakingMessageId(null);
          }
        };
        utter.onerror = () => {
          if (speakGenRef.current === expectedGen) {
            speakingMsgIdRef.current = null;
            setSpeakingMessageId(null);
          }
        };
        speakingMsgIdRef.current = messageId;
        setSpeakingMessageId(messageId);
        window.speechSynthesis.speak(utter);
      } catch {
        speakingMsgIdRef.current = null;
        setSpeakingMessageId(null);
      }
    },
    []
  );

  const speakMessage = useCallback(
    async (messageId: string, rawText: string) => {
      if (speakingMsgIdRef.current === messageId) {
        stopSpeaking();
        return;
      }
      stopSpeaking();
      const myGen = speakGenRef.current;
      const cleanText = stripMarkdownForSpeech(rawText);
      if (!cleanText) return;

      speakingMsgIdRef.current = messageId;
      setSpeakingMessageId(messageId);

      const abortCtrl = new AbortController();
      synthAbortRef.current = abortCtrl;

      try {
        const accessToken = await getAccessToken();
        if (speakGenRef.current !== myGen) return;
        if (!accessToken) {
          speakWithBrowserFallback(messageId, cleanText, myGen);
          return;
        }
        const res = await fetch(apiUrl('/api/voice/synthesize'), {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${accessToken}`,
          },
          body: JSON.stringify({ text: cleanText }),
          signal: abortCtrl.signal,
        });
        if (speakGenRef.current !== myGen) return;
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }
        const blob = await res.blob();
        if (speakGenRef.current !== myGen) return;

        const url = URL.createObjectURL(blob);
        audioUrlRef.current = url;
        const audio = new Audio(url);
        audioRef.current = audio;

        let playbackStarted = false;
        audio.onplay = () => {
          playbackStarted = true;
        };
        audio.onended = () => {
          if (speakGenRef.current === myGen) {
            stopSpeaking();
          }
        };
        audio.onerror = () => {
          if (speakGenRef.current !== myGen) return;
          if (!playbackStarted) {
            // Only fall back to browser TTS if neural MP3 playback itself failed to start
            audio.onended = null;
            audio.onerror = null;
            speakWithBrowserFallback(messageId, cleanText, myGen);
          } else {
            stopSpeaking();
          }
        };

        await audio.play();
      } catch (err: any) {
        if (err?.name === 'AbortError' || speakGenRef.current !== myGen) return;
        speakWithBrowserFallback(messageId, cleanText, myGen);
      }
    },
    [speakWithBrowserFallback, stopSpeaking]
  );

  return {
    isRecording,
    isTranscribing,
    interimTranscript,
    voiceError,
    clearVoiceError: () => setVoiceError(null),
    autoRadio,
    toggleAutoRadio,
    speakingMessageId,
    toggleRecording,
    speakMessage,
    stopSpeaking,
  };
}
