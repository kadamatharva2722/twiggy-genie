import { AlertTriangle, Clock, Minus, Plus, ShoppingBag, Trash2 } from 'lucide-react';
import StatusBanner from './StatusBanner';

function nextOrderLabel(nextOrder) {
  if (!nextOrder) return null;
  const extras = Array.isArray(nextOrder.extra_items) ? nextOrder.extra_items : [];
  if (extras.length > 0) {
    return `${nextOrder.name}, ${extras.map((it) => it.name).join(', ')}`;
  }
  return nextOrder.name;
}

export default function CartPanel({
  cart,
  nextOrder = null,
  loading = false,
  busy = false,
  error = null,
  onUpdateQty,
  onRemoveItem,
  onPreview,
}) {
  if (loading && !cart) {
    return (
      <div className="space-y-3">
        <div className="h-5 w-1/2 animate-pulse rounded bg-selected" />
        <div className="h-14 animate-pulse rounded-xl bg-selected" />
        <div className="h-10 animate-pulse rounded-full bg-selected" />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {error ? (
        <StatusBanner
          tone="error"
          code={error.code}
          message={error.message}
        />
      ) : null}

      {!cart || cart.is_empty || !cart.items?.length ? (
        <div className="rounded-2xl border border-dashed border-borderline bg-sidebar p-4 text-center">
          <ShoppingBag className="mx-auto h-5 w-5 text-muted" aria-hidden="true" />
          <p className="mt-2 text-sm text-muted">
            Your cart is empty — ask Genie to add a dish.
          </p>
        </div>
      ) : (
        <div className="rounded-2xl border border-borderline bg-canvas p-3.5">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-ink">
                {cart.restaurant_name}
              </div>
              <div className="text-xs text-muted">
                {cart.eta_minutes ? `ETA ~${cart.eta_minutes} min` : 'Ready to preview'}
              </div>
            </div>
            <span className="shrink-0 rounded-full bg-ok-soft px-2 py-0.5 text-[11px] font-medium text-ok">
              Open
            </span>
          </div>

          <ul className="mt-3 divide-y divide-borderline border-y border-borderline">
            {cart.items.map((item) => (
              <li key={item.dish_id} className="py-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium text-ink">{item.name}</div>
                  </div>
                  <div className="shrink-0 text-sm font-medium text-ink">
                    Rs {item.line_total}
                  </div>
                </div>
                <div className="mt-2 flex items-center justify-between">
                  <div className="inline-flex items-center gap-1 rounded-full border border-borderline p-0.5">
                    <button
                      type="button"
                      disabled={busy}
                      aria-label={`Decrease quantity of ${item.name}`}
                      onClick={() => onUpdateQty(item.dish_id, item.quantity - 1)}
                      className="flex h-6 w-6 items-center justify-center rounded-full text-ink hover:bg-selected disabled:opacity-50"
                    >
                      <Minus className="h-3 w-3" aria-hidden="true" />
                    </button>
                    <span className="min-w-[1.5rem] text-center text-xs font-medium text-ink">
                      {item.quantity}
                    </span>
                    <button
                      type="button"
                      disabled={busy || item.quantity >= 50}
                      aria-label={`Increase quantity of ${item.name}`}
                      onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                      className="flex h-6 w-6 items-center justify-center rounded-full text-ink hover:bg-selected disabled:opacity-50"
                    >
                      <Plus className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    aria-label={`Remove ${item.name}`}
                    onClick={() => onRemoveItem(item.dish_id)}
                    className="rounded-full p-1.5 text-muted hover:bg-danger-soft hover:text-danger disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </li>
            ))}
          </ul>

          <div className="mt-3 flex items-center justify-between">
            <span className="text-xs text-muted">No fees or taxes</span>
            <span className="text-sm font-semibold text-ink">Total Rs {cart.total}</span>
          </div>

          {cart.budget_warning && cart.budget_warning_message ? (
            <div className="mt-2.5 flex items-start gap-2 rounded-xl border border-warn/25 bg-warn-soft px-3 py-2 text-xs text-warn">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{cart.budget_warning_message}</span>
            </div>
          ) : null}

          <button
            type="button"
            disabled={busy}
            onClick={onPreview}
            className="mt-3 w-full rounded-full bg-accent px-4 py-2 text-sm font-medium text-white transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50"
          >
            Preview order
          </button>
        </div>
      )}

      {nextOrder ? (
        <div className="flex items-start gap-2 rounded-2xl border border-accent/25 bg-accent-soft px-3.5 py-2.5 text-xs text-ink">
          <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" aria-hidden="true" />
          <span className="min-w-0 break-words">
            Next order: <span className="font-semibold">{nextOrderLabel(nextOrder)}</span>, not placed yet
          </span>
        </div>
      ) : null}
    </div>
  );
}
