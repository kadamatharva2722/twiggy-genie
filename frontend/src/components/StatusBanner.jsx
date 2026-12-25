import { AlertCircle, AlertTriangle, CheckCircle2, RefreshCw } from 'lucide-react';

export default function StatusBanner({
  tone = 'error',
  code,
  message,
  onRetry,
  retryLabel = 'Retry',
  retryDisabled = false,
}) {
  const styles = {
    error: 'bg-danger-soft border-danger/25 text-danger',
    warning: 'bg-warn-soft border-warn/25 text-warn',
    success: 'bg-ok-soft border-ok/25 text-ok',
  };
  const Icon =
    tone === 'warning' ? AlertTriangle : tone === 'success' ? CheckCircle2 : AlertCircle;

  return (
    <div
      role={tone === 'success' ? 'status' : 'alert'}
      className={`flex flex-wrap items-start justify-between gap-2 rounded-2xl border px-3.5 py-2.5 text-sm ${styles[tone] || styles.error}`}
    >
      <div className="flex min-w-0 flex-1 items-start gap-2">
        <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <div className="min-w-0 flex-1 break-words">
          {code ? (
            <span className="mr-1.5 inline-block rounded-full bg-white/80 px-2 py-0.5 font-mono text-[11px] font-semibold">
              {code}
            </span>
          ) : null}
          <span>{message}</span>
        </div>
      </div>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          disabled={retryDisabled}
          className="inline-flex shrink-0 items-center gap-1 rounded-full border border-current/25 bg-white px-3 py-1 text-xs font-medium hover:bg-selected disabled:opacity-50"
        >
          <RefreshCw className="h-3 w-3" aria-hidden="true" />
          {retryLabel}
        </button>
      ) : null}
    </div>
  );
}
