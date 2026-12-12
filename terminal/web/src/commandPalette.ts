import { workspaces, type WorkstationName } from './workstation.ts';

export type TerminalAction =
  | { kind: 'workspace'; workspace: WorkstationName }
  | { kind: 'symbol_workspace'; symbol: string; workspace: 'Stock Intelligence' | 'Live Markets' | 'Multi-Stock Comparison' }
  | { kind: 'toggle_dock'; preset?: 'microstructure' | 'quant3d' | 'equity' };

const MNEMONICS: Record<string, WorkstationName> = {
  CC: 'Command Center',
  CMD: 'Command Center',
  HOME: 'Command Center',
  UNI: 'Securities Universe',
  UNIVERSE: 'Securities Universe',
  SEC: 'Securities Universe',
  SI: 'Stock Intelligence',
  FA: 'Stock Intelligence',
  DES: 'Stock Intelligence',
  LM: 'Live Markets',
  LIVE: 'Live Markets',
  MKT: 'Live Markets',
  '3D': 'Live Markets',
  COMP: 'Multi-Stock Comparison',
  MC: 'Multi-Stock Comparison',
  OB: 'Order Book',
  DOM: 'Order Book',
  BOOK: 'Order Book',
  HM: 'Market Depth',
  MD: 'Market Depth',
  DEPTH: 'Market Depth',
  OF: 'Order Flow',
  FLOW: 'Order Flow',
  TAPE: 'Order Flow',
  RP: 'Historical Replay',
  REPLAY: 'Historical Replay',
  SIM: 'Execution Simulator',
  EXEC: 'Execution Simulator',
  TCA: 'Execution Simulator',
  RES: 'Research & Validation',
  VAL: 'Research & Validation',
  LAB: 'Research & Validation',
  OPS: 'Operations',
  HEALTH: 'Operations',
};

const WORKSPACE_LIST = Object.keys(workspaces) as WorkstationName[];
const SYMBOL_RE = /^[A-Z][A-Z0-9.-]{0,9}$/;

export function parseTerminalCommand(raw: string): TerminalAction | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const upper = trimmed.toUpperCase();
  const parts = upper.split(/\s+/);

  if (parts[0] === 'DESK' || parts[0] === 'DOCK' || parts[0] === 'MULTI') {
    const sub = parts[1];
    if (sub === '3D' || sub === 'QUANT') return { kind: 'toggle_dock', preset: 'quant3d' };
    if (sub === 'EQ' || sub === 'EQUITY') return { kind: 'toggle_dock', preset: 'equity' };
    if (sub === 'MICRO' || sub === 'OB') return { kind: 'toggle_dock', preset: 'microstructure' };
    return { kind: 'toggle_dock' };
  }

  // Single mnemonic or numeric shortcut (1..9)
  if (parts.length === 1) {
    if (/^[1-9]$/.test(parts[0])) {
      const idx = Number(parts[0]) - 1;
      if (idx >= 0 && idx < WORKSPACE_LIST.length) {
        return { kind: 'workspace', workspace: WORKSPACE_LIST[idx] };
      }
    }
    if (MNEMONICS[parts[0]]) {
      return { kind: 'workspace', workspace: MNEMONICS[parts[0]] };
    }
    const exact = WORKSPACE_LIST.find((w) => w.toUpperCase() === upper);
    if (exact) return { kind: 'workspace', workspace: exact };
    if (SYMBOL_RE.test(parts[0])) {
      return { kind: 'symbol_workspace', symbol: parts[0], workspace: 'Stock Intelligence' };
    }
    return null;
  }

  // Two-token Bloomberg-style "<SYMBOL> <MNEMONIC>" e.g. "NVDA 3D", "AAPL SI", "MSFT COMP"
  if (parts.length === 2 && SYMBOL_RE.test(parts[0])) {
    const sym = parts[0];
    const fn = parts[1];
    if (fn === 'LM' || fn === 'LIVE' || fn === '3D' || fn === 'MKT') {
      return { kind: 'symbol_workspace', symbol: sym, workspace: 'Live Markets' };
    }
    if (fn === 'COMP' || fn === 'MC') {
      return { kind: 'symbol_workspace', symbol: sym, workspace: 'Multi-Stock Comparison' };
    }
    if (fn === 'SI' || fn === 'FA' || fn === 'DES' || fn === 'GO') {
      return { kind: 'symbol_workspace', symbol: sym, workspace: 'Stock Intelligence' };
    }
  }

  // Fuzzy prefix/substring match against workspace names
  const fuzzy = WORKSPACE_LIST.find((w) => w.toUpperCase().includes(upper));
  if (fuzzy) return { kind: 'workspace', workspace: fuzzy };

  return null;
}

export interface PaletteSuggestion {
  id: string;
  label: string;
  shortcut: string;
  hint: string;
  action: TerminalAction;
}

export function paletteSuggestions(query: string): PaletteSuggestion[] {
  const q = query.trim().toUpperCase();
  const base: PaletteSuggestion[] = [
    { id: 'dock-micro', label: 'Microstructure Multi-Pane Desk', shortcut: 'DESK', hint: 'Order Book + Heatmap + Analytics + Tape', action: { kind: 'toggle_dock', preset: 'microstructure' } },
    { id: 'dock-3d', label: 'Quantitative 3D Multi-Pane Desk', shortcut: 'DESK 3D', hint: 'Order Book + Quantitative 3D Studio', action: { kind: 'toggle_dock', preset: 'quant3d' } },
    { id: 'dock-eq', label: 'Equity Research Multi-Pane Desk', shortcut: 'DESK EQ', hint: 'Live Markets + Stock Intelligence', action: { kind: 'toggle_dock', preset: 'equity' } },
    ...WORKSPACE_LIST.map((ws, i) => ({
      id: `ws-${i}`,
      label: ws,
      shortcut: i < 9 ? `${i + 1}` : workspaces[ws].number,
      hint: workspaces[ws].group,
      action: { kind: 'workspace' as const, workspace: ws },
    })),
  ];

  const parsed = parseTerminalCommand(query);
  const out: PaletteSuggestion[] = [];
  if (parsed && parsed.kind === 'symbol_workspace') {
    out.push({
      id: `sym-${parsed.symbol}-${parsed.workspace}`,
      label: `${parsed.symbol} → ${parsed.workspace}`,
      shortcut: 'ENTER',
      hint: 'Security command',
      action: parsed,
    });
  }
  const filtered = q
    ? base.filter((item) => item.label.toUpperCase().includes(q) || item.shortcut.includes(q) || item.hint.toUpperCase().includes(q))
    : base;
  return [...out, ...filtered].slice(0, 10);
}
