import { AlertCircle, Check, Loader2 } from 'lucide-react';

const TOOL_LABELS = {
  search_restaurants: { active: 'Searching dishes…', done: 'Searched dishes' },
  get_menu: { active: 'Searching dishes…', done: 'Searched dishes' },
  add_to_cart: { active: 'Updating your cart…', done: 'Updated your cart' },
  view_cart: { active: 'Updating your cart…', done: 'Updated your cart' },
  preview_order: { active: 'Preparing preview…', done: 'Prepared preview' },
  place_order: { active: 'Placing your order…', done: 'Placed your order' },
  track_order: { active: 'Checking your order…', done: 'Checked your order' },
  cancel_order: { active: 'Cancelling your order…', done: 'Cancelled your order' },
};

const DEFAULT_LABEL = { active: 'Thinking…', done: 'Done' };

function labelFor(toolName, running) {
  const entry = TOOL_LABELS[toolName] || DEFAULT_LABEL;
  return running ? entry.active : entry.done;
}

export default function ToolTrace({ tools }) {
  if (!tools || tools.length === 0) return null;

  // Hide recoverable CART_CONFLICT steps so they never appear as errors to the user.
  const visible = tools.filter(
    (item) => !(item.status === 'error' && item.error_code === 'CART_CONFLICT'),
  );
  if (visible.length === 0) return null;

  return (
    <div className="mb-2 flex flex-col gap-1.5" aria-live="polite">
      {visible.map((tool, idx) => (
        <ToolTraceItem key={tool.call_id || idx} item={tool} />
      ))}
    </div>
  );
}

function ToolTraceItem({ item }) {
  const running = item.status === 'running';
  const failed = item.status === 'error';
  const text = failed ? 'Couldn’t finish that step' : labelFor(item.tool, running);

  return (
    <div className="max-w-full">
      <div
        className={`inline-flex max-w-full items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
          failed
            ? 'border-borderline bg-sidebar text-muted'
            : 'border-borderline bg-sidebar text-muted'
        }`}
      >
        {running ? (
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-accent" aria-hidden="true" />
        ) : failed ? (
          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-warn" aria-hidden="true" />
        ) : (
          <Check className="h-3.5 w-3.5 shrink-0 text-ok" aria-hidden="true" />
        )}
        <span className="truncate">{text}</span>
      </div>
    </div>
  );
}
