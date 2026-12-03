import test from 'node:test';
import assert from 'node:assert/strict';
import {
  niceTicks, formatPrice, formatQuantity, formatReturn, formatVolatility,
  formatTimeLabel, formatTimestamp, formatAgeNs, linearTicks, sampleTimeTicks,
} from './axisFormat.ts';
import {buildResearchPlot, syntheticResearch, equityBarResearch} from './research3d.ts';

test('niceTicks produces clean ascending financial intervals', () => {
  const ticks = niceTicks(98.9, 99.1, 5);
  assert.ok(ticks.length >= 3 && ticks.length <= 8);
  for (let i = 1; i < ticks.length; i++) assert.ok(ticks[i] > ticks[i - 1]);
  assert.deepEqual(niceTicks(100, 100, 5), [100]);
});

test('financial number formatters produce crisp human-readable strings', () => {
  assert.equal(formatPrice(99.02, 0.01), '99.02');
  assert.equal(formatPrice(64250, 100), '64,250');
  assert.equal(formatPrice(0.0045), '0.004500');
  assert.equal(formatQuantity(950), '950');
  assert.equal(formatQuantity(12400), '12.4K');
  assert.equal(formatQuantity(3250000), '3.25M');
  assert.equal(formatReturn(0.0025), '+25 bp');
  assert.equal(formatReturn(-0.0245), '−2.45%');
  assert.equal(formatVolatility(0.0125), '1.25%');
});

test('timestamp and age formatters never expose raw nanosecond integers', () => {
  const epochNs = '1735689600000000000'; // 2025-01-01T00:00:00.000Z
  assert.equal(formatTimestamp(epochNs), '2025-01-01 00:00:00.000 UTC');
  assert.equal(formatTimeLabel(epochNs, 60000), '00:00:00');
  assert.equal(formatTimeLabel(epochNs, 5 * 86400000), 'Jan 1');
  assert.equal(formatTimeLabel('250000000', 0), '+250 ms');
  assert.equal(formatAgeNs(120_000_000), '120 ms');
  assert.equal(formatAgeNs('1500000000'), '1.5 s');
  assert.equal(formatAgeNs(null), '—');
});

test('linearTicks and sampleTimeTicks map domain values into bounded world coordinates', () => {
  const ticks = linearTicks(100, 200, v => (v - 100) / 100 * 12 - 6, (v, s) => formatPrice(v, s), 5);
  assert.ok(ticks.length >= 3);
  assert.ok(ticks.every(t => t.at >= -6.01 && t.at <= 6.01));
  const tTicks = sampleTimeTicks([
    {ordinal: 1, time: '2025-01-02T14:30:00Z'},
    {ordinal: 2, time: '2025-01-03T14:30:00Z'},
    {ordinal: 3, time: '2025-01-06T14:30:00Z'},
  ], o => o, 3);
  assert.equal(tTicks.length, 3);
  assert.ok(tTicks.every(t => !/000000/.test(t.label)));
});

test('buildResearchPlot attaches purpose-built style, human-readable ticks, and terrain metadata', () => {
  const synth = syntheticResearch();
  const heightPlot = buildResearchPlot(synth, 'height', 'DEMO-A', 120);
  assert.equal(heightPlot.style, 'terrain');
  assert.deepEqual(heightPlot.titles, ['Price', 'Size', 'Time']);
  assert.ok(heightPlot.ticks && heightPlot.ticks.x.length >= 2 && heightPlot.ticks.y.length >= 2);
  assert.ok(heightPlot.terrain && heightPlot.terrain.rows > 1 && heightPlot.terrain.cols >= 2);

  const bars = Array.from({length: 20}, (_, i) => ({
    timestamp: `2025-01-${String(i + 2).padStart(2, '0')}T21:00:00Z`,
    open: 180 + i * 0.5, high: 181 + i * 0.5, low: 179 + i * 0.5, close: 180.4 + i * 0.6, volume: 1000000 + i * 50000,
  }));
  const eq = equityBarResearch('PLTR', bars, 'HISTORICAL_OBSERVED');
  const prPlot = buildResearchPlot(eq, 'price_return', 'PLTR', 20);
  assert.equal(prPlot.style, 'curtain');
  assert.deepEqual(prPlot.titles, ['Time', 'Price', 'Log Return']);
  assert.ok(prPlot.ticks && prPlot.ticks.x.length >= 2 && prPlot.ticks.y.length >= 2);

  const volPlot = buildResearchPlot(eq, 'realized_vol', 'PLTR', 20);
  assert.equal(volPlot.style, 'surface');
  assert.deepEqual(volPlot.titles, ['Time', 'Realized Vol', 'Horizon']);
});
