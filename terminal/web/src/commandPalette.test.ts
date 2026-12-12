import assert from 'node:assert/strict';
import test from 'node:test';
import { paletteSuggestions, parseTerminalCommand } from './commandPalette.ts';
import { clampSplitRatio, DEFAULT_DOCK_LAYOUTS, sanitizeDockLayout, stepSplitRatio } from './dockLayout.ts';

test('parseTerminalCommand resolves Bloomberg-style mnemonics and symbol routes', () => {
  assert.deepEqual(parseTerminalCommand('OB'), { kind: 'workspace', workspace: 'Order Book' });
  assert.deepEqual(parseTerminalCommand('hm'), { kind: 'workspace', workspace: 'Market Depth' });
  assert.deepEqual(parseTerminalCommand('tca'), { kind: 'workspace', workspace: 'Execution Simulator' });
  assert.deepEqual(parseTerminalCommand('NVDA 3D'), { kind: 'symbol_workspace', symbol: 'NVDA', workspace: 'Live Markets' });
  assert.deepEqual(parseTerminalCommand('AAPL SI'), { kind: 'symbol_workspace', symbol: 'AAPL', workspace: 'Stock Intelligence' });
  assert.deepEqual(parseTerminalCommand('MSFT COMP'), { kind: 'symbol_workspace', symbol: 'MSFT', workspace: 'Multi-Stock Comparison' });
  assert.deepEqual(parseTerminalCommand('TSLA'), { kind: 'symbol_workspace', symbol: 'TSLA', workspace: 'Stock Intelligence' });
  assert.deepEqual(parseTerminalCommand('DESK 3D'), { kind: 'toggle_dock', preset: 'quant3d' });
  assert.deepEqual(parseTerminalCommand('4'), { kind: 'workspace', workspace: 'Live Markets' });
  assert.equal(parseTerminalCommand('   '), null);
});

test('paletteSuggestions surfaces symbol action first for ticker commands', () => {
  const items = paletteSuggestions('NVDA 3D');
  assert.ok(items.length >= 1);
  assert.equal(items[0].label, 'NVDA → Live Markets');
});

test('dockLayout clamps split ratios and sanitizes corrupted persisted state', () => {
  assert.equal(clampSplitRatio(5), 22);
  assert.equal(clampSplitRatio(95), 78);
  assert.equal(clampSplitRatio(Number.NaN), 50);
  assert.equal(stepSplitRatio(34, 4), 38);
  assert.deepEqual(sanitizeDockLayout(null), DEFAULT_DOCK_LAYOUTS.microstructure);
  assert.deepEqual(sanitizeDockLayout({ preset: 'equity', splitX: 99, splitY: 10, maximizedPane: 'left' }), {
    preset: 'equity',
    splitX: 78,
    splitY: 25,
    maximizedPane: 'left',
  });
});
