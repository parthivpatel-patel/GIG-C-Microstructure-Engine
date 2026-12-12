export type DockPreset = 'microstructure' | 'quant3d' | 'equity';

export interface DockLayoutState {
  preset: DockPreset;
  splitX: number; // left pane percentage [22, 78]
  splitY: number; // top-right pane percentage [25, 78]
  maximizedPane: string | null;
}

export const DEFAULT_DOCK_LAYOUTS: Record<DockPreset, DockLayoutState> = {
  microstructure: { preset: 'microstructure', splitX: 34, splitY: 56, maximizedPane: null },
  quant3d: { preset: 'quant3d', splitX: 30, splitY: 60, maximizedPane: null },
  equity: { preset: 'equity', splitX: 50, splitY: 55, maximizedPane: null },
};

export function clampSplitRatio(pct: number, min = 22, max = 78): number {
  if (!Number.isFinite(pct)) return 50;
  return Math.max(min, Math.min(max, Math.round(pct * 10) / 10));
}

export function stepSplitRatio(current: number, delta: number, min = 22, max = 78): number {
  return clampSplitRatio(current + delta, min, max);
}

export function sanitizeDockLayout(raw: unknown): DockLayoutState {
  if (!raw || typeof raw !== 'object') return { ...DEFAULT_DOCK_LAYOUTS.microstructure };
  const obj = raw as Record<string, unknown>;
  const preset: DockPreset =
    obj.preset === 'quant3d' || obj.preset === 'equity' || obj.preset === 'microstructure'
      ? obj.preset
      : 'microstructure';
  const def = DEFAULT_DOCK_LAYOUTS[preset];
  return {
    preset,
    splitX: typeof obj.splitX === 'number' ? clampSplitRatio(obj.splitX) : def.splitX,
    splitY: typeof obj.splitY === 'number' ? clampSplitRatio(obj.splitY, 25, 78) : def.splitY,
    maximizedPane: typeof obj.maximizedPane === 'string' && obj.maximizedPane.length <= 32 ? obj.maximizedPane : null,
  };
}
