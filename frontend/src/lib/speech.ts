"use client";

/**
 * Browser-native speech — voice IN (dictation) and voice OUT (read aloud).
 *
 * Both are free and need no API key:
 *   - Recognition: Web Speech API (built into Chrome / Edge).
 *   - Synthesis:   window.speechSynthesis (uses the local Windows voices,
 *                  so speaking works fully offline).
 *
 * Honest limitation: recognition audio is sent to the browser vendor's
 * speech service (Google in Chrome, Microsoft in Edge) — it is not processed
 * on this machine. There is no "Roman Urdu" speech locale; select اردو to be
 * understood in Urdu, or English for Roman-Urdu-accented speech (accuracy
 * drops and the transcript comes back as English words).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

export type SpeechLang = { code: string; label: string; hint: string };

export const SPEECH_LANGS: SpeechLang[] = [
  { code: "en-US", label: "English", hint: "English / Roman Urdu accent" },
  { code: "ur-PK", label: "اردو (Urdu)", hint: "Urdu — bolen, Urdu mein likhega" },
];

/* eslint-disable @typescript-eslint/no-explicit-any */
type Recognition = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: ((e: any) => void) | null;
  onerror: ((e: any) => void) | null;
  onend: (() => void) | null;
};

type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as any;
  return w.SpeechRecognition || w.webkitSpeechRecognition || null;
}

export function dictationSupported(): boolean {
  return recognitionCtor() !== null;
}

export function ttsSupported(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window;
}

/** Strip markdown/emoji so the voice does not read out syntax. */
function forSpeaking(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " code section omitted. ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\*\*?([^*]+)\*\*?/g, "$1")
    .replace(/[#>*_|~\-]{1,}/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 1500);
}

export function stopSpeaking(): void {
  if (ttsSupported()) window.speechSynthesis.cancel();
}

/** Read text aloud with a local Windows voice. Returns false if unavailable. */
export function speak(text: string, lang = "en-US"): boolean {
  if (!ttsSupported()) return false;
  const clean = forSpeaking(text);
  if (!clean) return false;
  window.speechSynthesis.cancel();
  const utter = new SpeechSynthesisUtterance(clean);
  utter.lang = lang;
  utter.rate = 1;
  utter.pitch = 1;
  // Prefer a voice matching the language, but fall back to any local voice —
  // Windows ships different voice sets per edition.
  const voices = window.speechSynthesis.getVoices();
  const match = voices.find((v) => v.lang?.toLowerCase().startsWith(lang.slice(0, 2)));
  if (match) utter.voice = match;
  window.speechSynthesis.speak(utter);
  return true;
}

export type Dictation = {
  supported: boolean;
  listening: boolean;
  error: string;
  start: () => void;
  stop: () => void;
  toggle: () => void;
};

/**
 * Microphone dictation. Text streams into `onInterim` while listening;
 * when recognition ends the final transcript is handed to `onFinal`
 * (which the caller sends) — so speaking alone completes the action.
 */
export function useDictation(opts: {
  lang: string;
  onFinal: (text: string) => void;
  onInterim?: (text: string) => void;
}): Dictation {
  const [listening, setListening] = useState(false);
  const [error, setError] = useState("");
  const recRef = useRef<Recognition | null>(null);
  const finalRef = useRef("");
  // Guards so the transcript is handed over exactly once, and never after
  // the component has gone away.
  const doneRef = useRef(false);
  const deadRef = useRef(false);
  // Incremented on every start() so callbacks from a previous, aborted run
  // can never touch the current one.
  const runIdRef = useRef(0);
  const optsRef = useRef(opts);
  useEffect(() => {
    optsRef.current = opts; // always call the latest callbacks
  }, [opts]);

  const supported = useMemo(() => dictationSupported(), []);

  /** Hand the transcript over and leave the listening state. Idempotent. */
  const finalize = useCallback(() => {
    if (doneRef.current || deadRef.current) return;
    doneRef.current = true;
    setListening(false);
    const text = finalRef.current.trim();
    finalRef.current = "";
    if (text) optsRef.current.onFinal(text);
  }, []);

  // Unmount cleanly — never leave the microphone open.
  useEffect(
    () => () => {
      deadRef.current = true;
      runIdRef.current += 1; // invalidate every pending callback
      try {
        recRef.current?.abort();
      } catch {
        /* already stopped */
      }
      stopSpeaking();
    },
    [],
  );

  const stop = useCallback(() => {
    const runId = runIdRef.current;
    try {
      recRef.current?.stop();
    } catch {
      /* not running */
    }
    // Safety net: some environments (locked-down browsers, no real mic)
    // never fire onend, which would leave the button stuck on "listening".
    // Give pending results a moment, then finalize either way.
    window.setTimeout(() => {
      if (runIdRef.current === runId) finalize();
    }, 300);
    setListening(false);
  }, [finalize]);

  const start = useCallback(() => {
    const Ctor = recognitionCtor();
    if (!Ctor) {
      setError("Speech input is not available in this browser.");
      return;
    }
    const runId = ++runIdRef.current; // retire the previous run's callbacks
    if (recRef.current) {
      try {
        recRef.current.abort();
      } catch {
        /* previous run already finished */
      }
    }
    finalRef.current = "";
    doneRef.current = false;
    setError("");

    const rec = new Ctor();
    rec.lang = optsRef.current.lang;
    rec.continuous = true;
    rec.interimResults = true;

    rec.onresult = (event: any) => {
      if (deadRef.current || runIdRef.current !== runId) return;
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const res = event.results[i];
        const text = res[0]?.transcript ?? "";
        if (res.isFinal) finalRef.current += text;
        else interim += text;
      }
      optsRef.current.onInterim?.(`${finalRef.current}${interim}`.trim());
    };

    rec.onerror = (event: any) => {
      if (deadRef.current || runIdRef.current !== runId) return;
      const code = event?.error ?? "unknown";
      setError(
        code === "not-allowed" || code === "service-not-allowed"
          ? "Microphone blocked — allow mic access for this site."
          : code === "no-speech"
            ? "Kuch sunayi nahi diya — dobara bolen."
            : code === "network"
              ? "Speech service unreachable (check internet)."
              : `Speech error: ${code}`,
      );
      if (code === "not-allowed" || code === "service-not-allowed") {
        finalize(); // nothing will arrive — release the UI
      }
    };

    rec.onend = () => {
      if (runIdRef.current === runId) finalize();
    };

    recRef.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the microphone.");
      setListening(false);
      doneRef.current = true;
    }
  }, [finalize]);

  const toggle = useCallback(() => {
    if (listening) stop();
    else start();
  }, [listening, start, stop]);

  return { supported, listening, error, start, stop, toggle };
}
