import { useState } from 'react';
import { Check, ChevronDown, ChevronRight, Loader2, X } from 'lucide-react';

export default function ToolTrace({ tools }) {
  if (!tools || tools.length === 0) return null;
  return (
    <div className="mb-2 flex flex-col gap-1.5">
      {tools.map((tool, idx) => (
        <ToolTraceItem key={tool.call_id || `${tool.tool}-${idx}`} item={tool} />
      ))}
    </div>
  );
}

function ToolTraceItem({ item }) {
  const [open, setOpen] = useState(false);
  const running = item.status === 'running';
  const failed = item.status === 'error';

  const pillClasses = failed
    ? 'bg-danger-soft border-danger/25 text-danger'
    : 'bg-sidebar border-borderline text-muted';

  return (
    <div className="max-w-full">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className={`inline-flex max-w-full items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition hover:bg-selected ${pillClasses}`}
      >
        {open ? (
          <ChevronDown className="h-3 w-3 shrink-0" aria-hidden="true" />
        ) : (
          <ChevronRight className="h-3 w-3 shrink-0" aria-hidden="true" />
        )}
        {running ? (
          <Loader2 className="h-3 w-3 shrink-0 animate-spin text-accent" aria-hidden="true" />
        ) : failed ? (
          <X className="h-3 w-3 shrink-0 text-danger" aria-hidden="true" />
        ) : (
          <Check className="h-3 w-3 shrink-0 text-ok" aria-hidden="true" />
        )}
        <span className="truncate font-mono">{item.tool}</span>
        {failed && item.error_code ? (
          <span className="shrink-0 font-mono text-[11px]">{item.error_code}</span>
        ) : null}
        {!running && item.summary ? (
          <span className="truncate text-muted">· {item.summary}</span>
        ) : null}
        {!running && typeof item.duration_ms === 'number' ? (
          <span className="shrink-0 text-muted">{item.duration_ms}ms</span>
        ) : null}
      </button>

      {open ? (
        <div className="mt-1.5 max-w-full overflow-x-auto rounded-xl border border-borderline bg-sidebar p-2.5 font-mono text-[11px] text-ink">
          <div className="mb-1 text-muted">Arguments</div>
          <pre className="whitespace-pre-wrap break-words">
            {JSON.stringify(item.args || {}, null, 2)}
          </pre>
          {item.summary ? (
            <div className="mt-2 border-t border-borderline pt-1.5 text-muted">
              Result: <span className={failed ? 'text-danger' : 'text-ink'}>{item.summary}</span>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
