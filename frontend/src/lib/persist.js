const STORAGE_KEY = "launchsense_state_v1";
const MAX_THREADS = 10;
const MAX_MESSAGES_PER_THREAD = 40;

/**
 * Save threads + activeThreadId to localStorage.
 * Strips busy/error transient state so a refresh never shows a stuck spinner.
 * Limits threads and messages to prevent localStorage bloat and main-thread freezes.
 */
export function saveState(state) {
  try {
    const sanitized = {
      activeThreadId: state.activeThreadId,
      isSidebarCollapsed: state.isSidebarCollapsed,
      // Keep only the most recent MAX_THREADS threads
      threads: state.threads.slice(0, MAX_THREADS).map((t) => ({
        ...t,
        busy: false,
        phase: midGenerationPhase(t.phase) ? recoverPhase(t) : t.phase,
        stage: midGenerationPhase(t.phase) ? recoverStage(t) : t.stage,
        error: midGenerationPhase(t.phase) ? null : t.error,
        // Keep only the last MAX_MESSAGES_PER_THREAD messages per thread
        messages: t.messages.slice(-MAX_MESSAGES_PER_THREAD),
      })),
    };
    localStorage.setItem(STORAGE_KEY, JSON.stringify(sanitized));
  } catch {
    // localStorage full — try clearing old data and retry once
    try {
      localStorage.removeItem(STORAGE_KEY);
    } catch {
      // ignore
    }
  }
}

/** Load persisted state, or return null if nothing saved. */
export function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

/** Clear persisted state (e.g. on hard reset). */
export function clearState() {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore
  }
}

function midGenerationPhase(phase) {
  return phase === "generating" || phase === "validating";
}

function recoverPhase(thread) {
  if (thread.context) return "validation_ready";
  if (thread.messages.length > 0) return "intake";
  return "welcome";
}

function recoverStage(thread) {
  if (thread.context) return "validation_ready";
  if (thread.messages.length > 0) return "intake";
  return "welcome";
}
