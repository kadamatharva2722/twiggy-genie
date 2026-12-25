import { useEffect, useState } from 'react';
import { AlertTriangle, Clock, ShieldCheck } from 'lucide-react';

function formatCountdown(expiresAt) {
  if (!expiresAt) return null;
  const remainingSec = Math.max(0, Math.floor((new Date(expiresAt).getTime() - Date.now()) / 1000));
  const mins = Math.floor(remainingSec / 60);
  const secs = String(remainingSec % 60).padStart(2, '0');
  return { remainingSec, label: `${mins}:${secs}` };
}

export default function PreviewCard({
  preview,
  isActive = false,
  status = 'active', // 'active' | 'superseded' | 'confirmed' | 'cancelled'
  highValueStep = 0,
  disabled = false,
  onConfirm,
  onCancel,
}) {
  const [, setTick] = useState(0);

  useEffect(() => {
    if (!isActive || status !== 'active' || !preview?.expires_at) return undefined;
    const id = window.setInterval(() => setTick((t) => t + 1), 1000);
    return () => window.clearInterval(id);
  }, [isActive, status, preview?.expires_at]);

  if (!preview) return null;

  const countdown = formatCountdown(preview.expires_at);
  const expired = status === 'active' && countdown && countdown.remainingSec <= 0;
  const canAct = isActive && status === 'active' && !expired;
  const isHighValue = Boolean(preview.requires_high_value_confirmation);

  return (
    <div
      className={`mt-2 w-full max-w-md rounded-2xl border p-4 ${
        expired || status === 'superseded' || status === 'cancelled'
          ? 'border-borderline bg-sidebar opacity-80'
          : 'border-borderline bg-canvas'
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-ink">
          <ShieldCheck className="h-4 w-4 text-accent" aria-hidden="true" />
          Order Preview
        </div>
        {status === 'confirmed' ? (
          <span className="rounded-full bg-ok-soft px-2.5 py-0.5 text-xs font-medium text-ok">
            Confirmed
          </span>
        ) : status === 'cancelled' ? (
          <span className="rounded-full bg-selected px-2.5 py-0.5 text-xs font-medium text-muted">
            Cancelled
          </span>
        ) : status === 'superseded' ? (
          <span className="rounded-full bg-selected px-2.5 py-0.5 text-xs font-medium text-muted">
            Updated
          </span>
        ) : expired ? (
          <span className="rounded-full bg-selected px-2.5 py-0.5 text-xs font-medium text-muted">
            Expired
          </span>
        ) : countdown ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-accent-soft px-2.5 py-0.5 text-xs font-medium text-accent">
            <Clock className="h-3 w-3" aria-hidden="true" />
            {countdown.label} left
          </span>
        ) : null}
      </div>

      <div className="mt-2 text-xs text-muted">
        <span className="font-medium text-ink">{preview.restaurant_name}</span>
        {preview.delivery_address ? ` · ${preview.delivery_address}` : ''}
      </div>

      <ul className="mt-3 divide-y divide-borderline border-y border-borderline text-sm">
        {(preview.items || []).map((item) => (
          <li key={item.dish_id} className="flex items-center justify-between gap-2 py-2">
            <div className="min-w-0">
              <div className="truncate font-medium text-ink">
                {item.quantity}x {item.name}
              </div>
              <div className="font-mono text-[11px] text-muted">{item.dish_id}</div>
            </div>
            <span className="shrink-0 font-medium text-ink">Rs {item.line_total}</span>
          </li>
        ))}
      </ul>

      <div className="mt-3 flex items-center justify-between text-sm">
        <span className="text-muted">
          ETA ~{preview.eta_minutes} min · No fees or taxes
        </span>
        <span className="font-semibold text-ink">Total Rs {preview.total}</span>
      </div>

      {preview.budget_warning_message ? (
        <div className="mt-3 flex items-start gap-2 rounded-xl border border-warn/25 bg-warn-soft px-3 py-2 text-xs text-warn">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{preview.budget_warning_message}</span>
        </div>
      ) : null}

      {isHighValue && canAct ? (
        <div className="mt-3 flex items-start gap-2 rounded-xl border border-warn/30 bg-warn-soft px-3 py-2 text-xs text-warn">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>
            {highValueStep >= 1
              ? `Final check: tap Confirm again to place this Rs ${preview.total} order.`
              : `This order is Rs ${preview.total} (above Rs 2000). Two confirmations are required.`}
          </span>
        </div>
      ) : null}

      {expired ? (
        <p className="mt-3 text-xs text-muted">
          Preview expired — ask Genie to preview your cart again.
        </p>
      ) : canAct ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={disabled}
            onClick={onConfirm}
            className="inline-flex flex-1 items-center justify-center rounded-full bg-accent px-4 py-2 text-sm font-medium text-white transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50"
          >
            {highValueStep >= 1 ? 'Confirm again' : 'Confirm'}
          </button>
          <button
            type="button"
            disabled={disabled}
            onClick={onCancel}
            className="inline-flex flex-1 items-center justify-center rounded-full border border-borderline bg-canvas px-4 py-2 text-sm font-medium text-ink transition hover:bg-selected disabled:cursor-not-allowed disabled:opacity-50"
          >
            Cancel
          </button>
        </div>
      ) : null}
    </div>
  );
}
