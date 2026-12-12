import { useEffect, useMemo, useRef, useState } from 'react';
import { paletteSuggestions, parseTerminalCommand, type TerminalAction } from './commandPalette';

export function CommandPalette({
  open,
  onClose,
  onExecute,
}: {
  open: boolean;
  onClose: () => void;
  onExecute: (action: TerminalAction) => void;
}) {
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const items = useMemo(() => paletteSuggestions(query), [query]);

  useEffect(() => {
    if (open) {
      setQuery('');
      setActiveIndex(0);
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open]);

  if (!open) return null;

  const commit = (action: TerminalAction | null) => {
    if (!action) return;
    onExecute(action);
    onClose();
  };

  return (
    <div
      className="cmd-palette-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Terminal command palette"
      data-testid="command-palette"
      onClick={onClose}
    >
      <div className="cmd-palette" onClick={(e) => e.stopPropagation()}>
        <div className="cmd-palette-input-row">
          <span className="cmd-palette-prompt">&gt;</span>
          <input
            ref={inputRef}
            type="text"
            className="cmd-palette-input"
            value={query}
            placeholder="Command or ticker (e.g. NVDA 3D, AAPL SI, OB, HM, TCA, DESK)…"
            aria-label="Terminal command input"
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIndex(0);
            }}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.preventDefault();
                onClose();
              } else if (e.key === 'ArrowDown') {
                e.preventDefault();
                setActiveIndex((i) => Math.min(items.length - 1, i + 1));
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setActiveIndex((i) => Math.max(0, i - 1));
              } else if (e.key === 'Enter') {
                e.preventDefault();
                const picked = items[activeIndex]?.action ?? parseTerminalCommand(query);
                commit(picked);
              }
            }}
          />
          <kbd className="cmd-palette-kbd">ESC</kbd>
        </div>
        <div className="cmd-palette-list" role="listbox">
          {items.map((item, idx) => (
            <button
              key={item.id}
              type="button"
              role="option"
              aria-selected={idx === activeIndex}
              className={`cmd-palette-item${idx === activeIndex ? ' active' : ''}`}
              onMouseEnter={() => setActiveIndex(idx)}
              onClick={() => commit(item.action)}
            >
              <span className="cmd-palette-label">{item.label}</span>
              <span className="cmd-palette-meta">
                <span className="cmd-palette-hint">{item.hint}</span>
                <kbd className="cmd-palette-kbd">{item.shortcut}</kbd>
              </span>
            </button>
          ))}
        </div>
        <div className="cmd-palette-footer">
          <span><kbd>Ctrl+K</kbd> Command</span>
          <span><kbd>Alt+D</kbd> Multi-Pane Desk</span>
          <span><kbd>1</kbd>–<kbd>9</kbd> Workspaces</span>
          <span><kbd>TICKER 3D</kbd> Live Studio</span>
        </div>
      </div>
    </div>
  );
}
