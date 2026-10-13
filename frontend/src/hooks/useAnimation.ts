import { useCallback, useEffect, useRef, useState } from "react";

/** 0 থেকে total পর্যন্ত ধাপ এগোনো, প্রতি সেকেন্ডে `speed` ধাপ। `runKey` বদলালে (নতুন ফল) শুরু থেকে আবার চলে। */
export function useAnimation(total: number, speed: number, runKey: unknown) {
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const speedRef = useRef(speed);
  speedRef.current = speed;

  useEffect(() => {
    setStep(0);
    setPlaying(total > 0);
  }, [runKey, total]);

  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      setStep((s) => {
        const next = s + dt * speedRef.current;
        if (next >= total) {
          setPlaying(false);
          return total;
        }
        return next;
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, total]);

  const play = useCallback(() => {
    setStep((s) => (s >= total ? 0 : s));
    setPlaying(true);
  }, [total]);
  const pause = useCallback(() => setPlaying(false), []);
  const skip = useCallback(() => {
    setPlaying(false);
    setStep(total);
  }, [total]);

  return { step, playing, play, pause, skip, done: step >= total };
}
