/**
 * GENERAL UI: sound feedback, toast messages, search progress banner,
 * the "⋯" settings menu and the sideways-scrolling button rows.
 */
import { state } from "./state.js";

// ---------- Sound feedback (Web Audio, no sound files) ----------
const audioCtx = (typeof window.AudioContext !== "undefined" || typeof window.webkitAudioContext !== "undefined")
  ? new (window.AudioContext || window.webkitAudioContext)()
  : null;

function playTone(freq, type = "sine", duration = 0.12, gainVal = 0.08) {
  if (!state.soundEnabled || !audioCtx) return;
  try {
    if (audioCtx.state === "suspended") audioCtx.resume();
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, audioCtx.currentTime);
    gain.gain.setValueAtTime(gainVal, audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + duration);
    osc.connect(gain);
    gain.connect(audioCtx.destination);
    osc.start();
    osc.stop(audioCtx.currentTime + duration);
  } catch (e) {}
}

export function soundClick() { playTone(600, "triangle", 0.08, 0.06); }
export function soundSuccess() {
  playTone(523.25, "sine", 0.1, 0.08);
  setTimeout(() => playTone(659.25, "sine", 0.14, 0.08), 100);
  setTimeout(() => playTone(783.99, "sine", 0.22, 0.1), 210);
}
export function soundWarn() {
  playTone(320, "sawtooth", 0.14, 0.08);
  setTimeout(() => playTone(270, "sawtooth", 0.18, 0.08), 110);
}

// ---------- Toast & search status ----------
const toastEl = document.getElementById("toast");
let toastTimer = null;

export function showToast(message, type = "info", ms = 4000) {
  if (toastTimer) clearTimeout(toastTimer);
  toastEl.textContent = message;
  toastEl.className = `toast toast-${type}`;
  toastEl.classList.remove("hidden");
  toastTimer = setTimeout(() => toastEl.classList.add("hidden"), ms);
}

const searchStatusEl = document.getElementById("search-status");
export function setSearchStatus(text) {
  if (!searchStatusEl) return;
  searchStatusEl.textContent = text || "";
  searchStatusEl.classList.toggle("hidden", !text);
}

// ---------- Buttons & menus ----------
export function initUi() {
  // Sound on / off
  const btnSound = document.getElementById("btn-sound");
  btnSound.addEventListener("click", () => {
    state.soundEnabled = !state.soundEnabled;
    btnSound.textContent = state.soundEnabled ? "🔊 Sound" : "🔇 Muted";
    btnSound.classList.toggle("active", state.soundEnabled);
    showToast(state.soundEnabled ? "🔊 Audio feedback enabled" : "🔇 Audio muted", "info");
    if (state.soundEnabled) soundClick();
  });

  // "⋯" settings menu
  const navMore = document.getElementById("nav-more");
  const btnNavMore = document.getElementById("btn-nav-more");
  const setMoreMenuOpen = (open) => {
    navMore.classList.toggle("open", open);
    btnNavMore.setAttribute("aria-expanded", open ? "true" : "false");
  };
  btnNavMore.addEventListener("click", (e) => {
    e.stopPropagation();
    setMoreMenuOpen(!navMore.classList.contains("open"));
  });
  document.addEventListener("click", (e) => {
    if (navMore.classList.contains("open") && !navMore.contains(e.target)) setMoreMenuOpen(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") setMoreMenuOpen(false);
  });

  // Button rows that scroll sideways when they don't fit (faded edges show there is more)
  const hScrollRows = document.querySelectorAll(".h-scroll");
  const updateScrollFade = (el) => {
    const max = el.scrollWidth - el.clientWidth;
    el.classList.toggle("fade-left", max > 1 && el.scrollLeft > 1);
    el.classList.toggle("fade-right", max > 1 && el.scrollLeft < max - 1);
  };
  hScrollRows.forEach(el => {
    el.addEventListener("wheel", (e) => {
      if (el.scrollWidth <= el.clientWidth) return;
      if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
      el.scrollLeft += e.deltaY;
      e.preventDefault();
    }, { passive: false });
    el.addEventListener("scroll", () => updateScrollFade(el), { passive: true });
    updateScrollFade(el);
  });
  window.addEventListener("resize", () => hScrollRows.forEach(updateScrollFade));
  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(() => hScrollRows.forEach(updateScrollFade));
    hScrollRows.forEach(el => {
      ro.observe(el);
      [...el.children].forEach(child => ro.observe(child));
    });
  }
}
