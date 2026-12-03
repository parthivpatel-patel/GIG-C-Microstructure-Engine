import test from 'node:test';
import assert from 'node:assert/strict';
import {PLAYBACK_SPEEDS, chronologicalOrdinals, nextPlaybackStep, playbackIntervalMs, startOrdinal} from './playback.ts';

test('playback speeds strictly decrease step interval without dropping below frame budget', () => {
  const intervals = PLAYBACK_SPEEDS.map(playbackIntervalMs);
  assert.deepEqual(PLAYBACK_SPEEDS, [0.5, 1, 2, 5, 10]);
  for (let i = 1; i < intervals.length; i++) assert.ok(intervals[i] < intervals[i - 1]);
  assert.ok(intervals.at(-1)! >= 40);
});

test('chronologicalOrdinals deduplicates and sorts strictly ascending without inventing values', () => {
  assert.deepEqual(chronologicalOrdinals([5, 2, 5, 1, 3, 2]), [1, 2, 3, 5]);
  assert.deepEqual(chronologicalOrdinals([]), []);
});

test('nextPlaybackStep advances chronologically and respects loop flag', () => {
  const seq = [10, 20, 30, 40];
  assert.equal(startOrdinal(seq, 2), 20);
  assert.deepEqual(nextPlaybackStep(seq, null, false, 2), {ordinal: 20, done: false});
  assert.deepEqual(nextPlaybackStep(seq, 20, false, 2), {ordinal: 30, done: false});
  assert.deepEqual(nextPlaybackStep(seq, 30, false, 2), {ordinal: 40, done: false});
  assert.deepEqual(nextPlaybackStep(seq, 40, false, 2), {ordinal: 40, done: true});
  assert.deepEqual(nextPlaybackStep(seq, 40, true, 2), {ordinal: 20, done: false});
});

test('nextPlaybackStep handles empty or single-observation datasets safely', () => {
  assert.deepEqual(nextPlaybackStep([], null, true), {ordinal: null, done: true});
  assert.deepEqual(nextPlaybackStep([7], 7, false), {ordinal: 7, done: true});
  assert.deepEqual(nextPlaybackStep([7], 7, true), {ordinal: 7, done: false});
});
