import { useCallback, useRef } from 'react';
import { clampSplitRatio, stepSplitRatio, type DockLayoutState, type DockPreset } from './dockLayout';

export interface DockPaneSpec {
  id: string;
  title: string;
  badge?: string;
  content: React.ReactNode;
}

export function DockWorkspace({
  layout,
  onChange,
  onExit,
  panes,
}: {
  layout: DockLayoutState;
  onChange: (next: DockLayoutState) => void;
  onExit: () => void;
  panes: {
    left: DockPaneSpec;
    topRight: DockPaneSpec;
    bottomRight?: DockPaneSpec;
  };
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const rightColRef = useRef<HTMLDivElement>(null);

  const startDragX = useCallback(
    (e: React.PointerEvent) => {
      e.preventDefault();
      const target = e.currentTarget as HTMLElement;
      target.setPointerCapture(e.pointerId);
      const onMove = (ev: PointerEvent) => {
        const rect = containerRef.current?.getBoundingClientRect();
        if (!rect || rect.width <= 0) return;
        const pct = ((ev.clientX - rect.left) / rect.width) * 100;
        onChange({ ...layout, splitX: clampSplitRatio(pct) });
      };
      const onUp = () => {
        target.removeEventListener('pointermove', onMove);
        target.removeEventListener('pointerup', onUp);
      };
      target.addEventListener('pointermove', onMove);
      target.addEventListener('pointerup', onUp);
    },
    [layout, onChange],
  );

  const startDragY = useCallback(
    (e: React.PointerEvent) => {
      e.preventDefault();
      const target = e.currentTarget as HTMLElement;
      target.setPointerCapture(e.pointerId);
      const onMove = (ev: PointerEvent) => {
        const rect = rightColRef.current?.getBoundingClientRect();
        if (!rect || rect.height <= 0) return;
        const pct = ((ev.clientY - rect.top) / rect.height) * 100;
        onChange({ ...layout, splitY: clampSplitRatio(pct, 25, 78) });
      };
      const onUp = () => {
        target.removeEventListener('pointermove', onMove);
        target.removeEventListener('pointerup', onUp);
      };
      target.addEventListener('pointermove', onMove);
      target.addEventListener('pointerup', onUp);
    },
    [layout, onChange],
  );

  const toggleMax = (id: string) => {
    onChange({ ...layout, maximizedPane: layout.maximizedPane === id ? null : id });
  };

  const renderPane = (pane: DockPaneSpec) => {
    const isMax = layout.maximizedPane === pane.id;
    return (
      <section className={`dock-pane${isMax ? ' dock-pane-max' : ''}`} data-pane={pane.id}>
        <header className="dock-pane-bar">
          <div className="dock-pane-title">
            <span>{pane.title}</span>
            {pane.badge && <span className="dock-pane-badge">{pane.badge}</span>}
          </div>
          <button
            type="button"
            className="dock-pane-btn"
            aria-label={isMax ? `Restore ${pane.title}` : `Maximize ${pane.title}`}
            title={isMax ? 'Restore split' : 'Maximize pane'}
            onClick={() => toggleMax(pane.id)}
          >
            {isMax ? '⤡' : '⤢'}
          </button>
        </header>
        <div className="dock-pane-body">{pane.content}</div>
      </section>
    );
  };

  const presets: { id: DockPreset; label: string }[] = [
    { id: 'microstructure', label: 'Microstructure' },
    { id: 'quant3d', label: 'Quant 3D' },
    { id: 'equity', label: 'Equity Research' },
  ];

  const allPanes = [panes.left, panes.topRight, ...(panes.bottomRight ? [panes.bottomRight] : [])];
  const maximized = layout.maximizedPane ? allPanes.find((p) => p.id === layout.maximizedPane) : null;

  return (
    <div className="dock-workspace" data-testid="dock-workspace">
      <div className="dock-toolbar">
        <div className="dock-preset-group" role="group" aria-label="Multi-pane desk presets">
          {presets.map((p) => (
            <button
              key={p.id}
              type="button"
              aria-pressed={layout.preset === p.id}
              className={layout.preset === p.id ? 'active' : ''}
              onClick={() => onChange({ ...layout, preset: p.id, maximizedPane: null })}
            >
              {p.label}
            </button>
          ))}
        </div>
        <div className="dock-toolbar-actions">
          <span className="dock-shortcut-hint">Drag dividers · Alt+D exit</span>
          <button type="button" onClick={onExit}>Single View</button>
        </div>
      </div>

      {maximized ? (
        <div className="dock-max-host">{renderPane(maximized)}</div>
      ) : (
        <div className="dock-split-h" ref={containerRef}>
          <div className="dock-col" style={{ width: `${layout.splitX}%` }}>
            {renderPane(panes.left)}
          </div>
          <div
            className="dock-splitter-v"
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize left and right panes"
            aria-valuenow={Math.round(layout.splitX)}
            tabIndex={0}
            onPointerDown={startDragX}
            onKeyDown={(e) => {
              if (e.key === 'ArrowLeft') onChange({ ...layout, splitX: stepSplitRatio(layout.splitX, -3) });
              if (e.key === 'ArrowRight') onChange({ ...layout, splitX: stepSplitRatio(layout.splitX, 3) });
            }}
          />
          <div className="dock-col dock-col-right" ref={rightColRef} style={{ width: `${100 - layout.splitX}%` }}>
            {panes.bottomRight ? (
              <>
                <div className="dock-row" style={{ height: `${layout.splitY}%` }}>
                  {renderPane(panes.topRight)}
                </div>
                <div
                  className="dock-splitter-h"
                  role="separator"
                  aria-orientation="horizontal"
                  aria-label="Resize top and bottom panes"
                  aria-valuenow={Math.round(layout.splitY)}
                  tabIndex={0}
                  onPointerDown={startDragY}
                  onKeyDown={(e) => {
                    if (e.key === 'ArrowUp') onChange({ ...layout, splitY: stepSplitRatio(layout.splitY, -3, 25, 78) });
                    if (e.key === 'ArrowDown') onChange({ ...layout, splitY: stepSplitRatio(layout.splitY, 3, 25, 78) });
                  }}
                />
                <div className="dock-row" style={{ height: `${100 - layout.splitY}%` }}>
                  {renderPane(panes.bottomRight)}
                </div>
              </>
            ) : (
              renderPane(panes.topRight)
            )}
          </div>
        </div>
      )}
    </div>
  );
}
