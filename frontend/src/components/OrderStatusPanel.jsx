import { PackageCheck } from 'lucide-react';
import { ORDER_STATUS_LABELS, ORDER_STEPS } from '../lib/constants';
import StatusBanner from './StatusBanner';

export default function OrderStatusPanel({
  orders = [],
  loading = false,
  cancellingId = null,
  error = null,
  onCancelOrder,
}) {
  if (loading && orders.length === 0) {
    return <div className="h-24 animate-pulse rounded-2xl bg-selected" />;
  }

  return (
    <div className="space-y-2.5">
      {error ? (
        <StatusBanner tone="error" code={error.code} message={error.message} />
      ) : null}

      {orders.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-borderline bg-sidebar p-4 text-center text-xs text-muted">
          <PackageCheck className="mx-auto mb-1.5 h-4 w-4 text-muted" aria-hidden="true" />
          No orders yet.
        </div>
      ) : (
        orders.slice(0, 3).map((order) => {
          const isCancelled = order.status === 'CANCELLED';
          const isDelivered = order.status === 'DELIVERED';
          const activeIndex = ORDER_STEPS.indexOf(order.status);

          return (
            <div
              key={order.order_id}
              className="rounded-2xl border border-borderline bg-canvas p-3.5 text-sm"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="truncate font-mono text-xs font-semibold text-ink">
                    {order.order_id}
                  </div>
                  <div className="truncate text-xs text-muted">{order.restaurant_name}</div>
                </div>
                <span
                  className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                    isCancelled
                      ? 'bg-danger-soft text-danger'
                      : isDelivered
                        ? 'bg-ok-soft text-ok'
                        : 'bg-accent-soft text-accent'
                  }`}
                >
                  {ORDER_STATUS_LABELS[order.status] || order.status}
                </span>
              </div>

              {!isCancelled ? (
                <div
                  className="mt-3 flex items-center gap-1"
                  aria-label={`Order status: ${ORDER_STATUS_LABELS[order.status] || order.status}`}
                >
                  {ORDER_STEPS.map((step, i) => (
                    <div
                      key={step}
                      title={ORDER_STATUS_LABELS[step]}
                      className={`h-1.5 flex-1 rounded-full transition ${
                        i <= activeIndex
                          ? isDelivered
                            ? 'bg-ok'
                            : 'bg-accent'
                          : 'bg-selected'
                      }`}
                    />
                  ))}
                </div>
              ) : null}

              <div className="mt-2.5 flex items-center justify-between text-xs text-muted">
                <span>ETA ~{order.eta_minutes} min</span>
                <span className="font-medium text-ink">Rs {order.total}</span>
              </div>

              {order.can_cancel ? (
                <button
                  type="button"
                  disabled={cancellingId === order.order_id}
                  onClick={() => onCancelOrder(order.order_id)}
                  className="mt-2.5 w-full rounded-full border border-danger/30 bg-danger-soft px-3 py-1.5 text-xs font-medium text-danger transition hover:bg-danger/10 disabled:opacity-50"
                >
                  {cancellingId === order.order_id ? 'Cancelling...' : 'Cancel order'}
                </button>
              ) : null}
            </div>
          );
        })
      )}
    </div>
  );
}
