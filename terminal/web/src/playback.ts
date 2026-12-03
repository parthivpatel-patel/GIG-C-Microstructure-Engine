/**
 * Deterministic chronological playback helpers for 3D quantitative models.
 * Strictly advances over genuine retained observation ordinals — never fabricates samples.
 */
export const PLAYBACK_SPEEDS = [0.5, 1, 2, 5, 10] as const;
export type PlaybackSpeed = typeof PLAYBACK_SPEEDS[number];

/** Base step period at 1x speed (ms per chronological observation). */
const BASE_STEP_MS = 480;

export function playbackIntervalMs(speed: PlaybackSpeed): number {
  return Math.max(40, Math.round(BASE_STEP_MS / speed));
}

/** Deduplicate and sort actual observation ordinals chronologically ascending. */
export function chronologicalOrdinals(ordinals: number[]): number[] {
  return [...new Set(ordinals.filter(Number.isSafeInteger))].sort((a, b) => a - b);
}

/**
 * Choose the starting ordinal when beginning playback from the start.
 * Ensures at least `minVisible` real observations are in frame if available (e.g. 2 for returns).
 */
export function startOrdinal(sortedOrdinals: number[], minVisible = 2): number | null {
  if (!sortedOrdinals.length) return null;
  const idx = Math.min(sortedOrdinals.length - 1, Math.max(0, minVisible - 1));
  return sortedOrdinals[idx];
}

/**
 * Advance one genuine chronological observation.
 * Returns `{ordinal, done}` where `done: true` means end reached with `loop === false`.
 */
export function nextPlaybackStep(
  sortedOrdinals: number[],
  currentOrdinal: number | null,
  loop: boolean,
  minVisible = 2,
): {ordinal: number | null; done: boolean} {
  if (!sortedOrdinals.length) return {ordinal: null, done: true};
  if (sortedOrdinals.length === 1) return {ordinal: sortedOrdinals[0], done: !loop};

  const first = startOrdinal(sortedOrdinals, minVisible)!;
  if (currentOrdinal === null) return {ordinal: first, done: false};

  const idx = sortedOrdinals.findIndex(o => o >= currentOrdinal);
  if (idx < 0 || idx >= sortedOrdinals.length - 1) {
    return loop ? {ordinal: first, done: false} : {ordinal: sortedOrdinals[sortedOrdinals.length - 1], done: true};
  }
  return {ordinal: sortedOrdinals[idx + 1], done: false};
}
