import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowUp, Loader2, Menu, ShoppingBag, X } from 'lucide-react';
import AppShell from '../components/AppShell';
import BrandMark from '../components/BrandMark';
import CartPanel from '../components/CartPanel';
import OrderStatusPanel from '../components/OrderStatusPanel';
import PreviewCard from '../components/PreviewCard';
import StatusBanner from '../components/StatusBanner';
import ToolTrace from '../components/ToolTrace';
import { api } from '../lib/api';
import {
  formatAllergenLabel,
  formatDietLabel,
  isTerminalOrderStatus,
} from '../lib/constants';
import { streamChat } from '../lib/sse';

const SUGGESTIONS = [
  'Order something spicy under Rs 300',
  'Quick meal within 25 minutes',
  'Show me vegetarian dinner options',
];

function makeLocalId() {
  return `m_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

export default function ChatPage({ user, onLogout }) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);

  const [conversations, setConversations] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const conversationIdRef = useRef(null);

  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [pendingPreview, setPendingPreview] = useState(null);
  const [orderQueue, setOrderQueue] = useState([]);
  const [confirmClearAction, setConfirmClearAction] = useState(null); // { type: 'new_order' | 'delete', convId?: string }
  const [queueNotice, setQueueNotice] = useState(null);

  const [cart, setCart] = useState(null);
  const [cartLoading, setCartLoading] = useState(true);
  const [cartBusy, setCartBusy] = useState(false);
  const [cartError, setCartError] = useState(null);

  const [orders, setOrders] = useState([]);
  const [ordersLoading, setOrdersLoading] = useState(true);
  const [ordersError, setOrdersError] = useState(null);
  const [cancellingId, setCancellingId] = useState(null);

  const [chatError, setChatError] = useState(null);
  const [lastRetryMessage, setLastRetryMessage] = useState(null);

  const scrollRef = useRef(null);

  const syncConversationId = (nextId) => {
    conversationIdRef.current = nextId;
    setConversationId(nextId);
  };

  const refreshConversations = useCallback(async () => {
    try {
      const data = await api.listConversations();
      setConversations(data.conversations || []);
    } catch {
      // Non-blocking
    }
  }, []);

  const refreshCart = useCallback(async () => {
    try {
      const data = await api.getCart();
      setCart(data);
      setCartError(null);
    } catch (err) {
      setCartError({ code: err.code, message: err.message });
    } finally {
      setCartLoading(false);
    }
  }, []);

  const refreshOrders = useCallback(async () => {
    try {
      const data = await api.listOrders();
      setOrders(data.orders || []);
      setOrdersError(null);
    } catch (err) {
      setOrdersError({ code: err.code, message: err.message });
    } finally {
      setOrdersLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshConversations();
    refreshCart();
    refreshOrders();
  }, [refreshConversations, refreshCart, refreshOrders]);

  // Poll order status every 5s while any order is non-terminal.
  useEffect(() => {
    const hasActive = orders.some((o) => !isTerminalOrderStatus(o.status));
    if (!hasActive) return undefined;
    const id = window.setInterval(refreshOrders, 5000);
    return () => window.clearInterval(id);
  }, [orders, refreshOrders]);

  // Auto-scroll chat thread on message updates.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [messages, sending, chatError]);

  // Close mobile bottom sheet with Escape.
  useEffect(() => {
    if (!sheetOpen) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') setSheetOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [sheetOpen]);

  const resetChatState = useCallback(() => {
    syncConversationId(null);
    setMessages([]);
    setPendingPreview(null);
    setOrderQueue([]);
    setChatError(null);
    setLastRetryMessage(null);
  }, []);

  const hasActiveCartItems = Boolean(cart && !cart.is_empty && cart.items?.length > 0);

  const handleNewOrder = () => {
    if (sending) return;
    if (hasActiveCartItems || orderQueue.length > 0) {
      setConfirmClearAction({ type: 'new_order' });
      return;
    }
    setQueueNotice(null);
    resetChatState();
  };

  const handleSelectConversation = async (id) => {
    if (sending) return;
    setChatError(null);
    setQueueNotice(null);
    setLastRetryMessage(null);
    try {
      const data = await api.getConversation(id);
      const conv = data.conversation;
      syncConversationId(conv.id);
      const activeCid = conv.pending_confirmation?.confirmation_id || null;
      setMessages(
        (conv.messages || []).map((m, idx) => {
          const prev = m.preview || null;
          const isActivePrev = Boolean(prev && activeCid && prev.confirmation_id === activeCid);
          return {
            id: `hist_${idx}_${m.created_at || idx}`,
            role: m.role,
            content: m.content || '',
            tools: [],
            preview: prev,
            previewStatus: isActivePrev ? 'active' : prev ? 'superseded' : undefined,
            suggestions: [],
          };
        }),
      );
      setPendingPreview(conv.pending_confirmation || null);
      setOrderQueue(Array.isArray(conv.order_queue) ? conv.order_queue : []);
      refreshCart();
    } catch (err) {
      setChatError({ code: err.code, message: err.message });
    }
  };

  const handleDeleteConversation = async (id) => {
    if (id === conversationIdRef.current && (hasActiveCartItems || orderQueue.length > 0)) {
      setConfirmClearAction({ type: 'delete', convId: id });
      return;
    }
    try {
      await api.deleteConversation(id);
      if (id === conversationIdRef.current) {
        resetChatState();
      }
      refreshConversations();
    } catch (err) {
      setChatError({ code: err.code, message: err.message });
    }
  };

  const executeClearChoice = async ({ clearCart }) => {
    const action = confirmClearAction;
    setConfirmClearAction(null);
    if (!action) return;
    try {
      if (action.type === 'delete' && action.convId) {
        await api.deleteConversation(action.convId);
        refreshConversations();
      }
      if (clearCart) {
        await api.clearCart();
        setCart({ is_empty: true, items: [], total: 0 });
        setQueueNotice(null);
      } else if (hasActiveCartItems && cart?.restaurant_name) {
        setQueueNotice(
          `Your waiting queue was cleared. Your active cart from ${cart.restaurant_name} is still saved.`,
        );
      } else {
        setQueueNotice(null);
      }
      resetChatState();
    } catch (err) {
      setChatError({ code: err.code, message: err.message });
    }
  };

  const sendMessage = useCallback(
    async (rawText, { isConfirmAction = false } = {}) => {
      const text = rawText.trim();
      if (!text || sending) return;

      setSending(true);
      setChatError(null);
      setLastRetryMessage(null);
      if (!isConfirmAction) {
        setInput('');
      }

      const userMsgId = makeLocalId();
      const assistantMsgId = makeLocalId();

      // Mark any earlier preview cards as superseded if user sends a new non-confirm message.
      setMessages((prev) => [
        ...prev.map((m) =>
          !isConfirmAction && m.preview && m.previewStatus === 'active'
            ? { ...m, previewStatus: 'superseded' }
            : m,
        ),
        { id: userMsgId, role: 'user', content: text },
        {
          id: assistantMsgId,
          role: 'assistant',
          content: '',
          tools: [],
          preview: null,
          previewStatus: 'active',
          suggestions: [],
        },
      ]);

      let sawErrorEvent = null;
      let sawOrderEvent = false;
      let sawNewPreview = false;

      try {
        await streamChat({
          message: text,
          conversationId: conversationIdRef.current,
          onEvent: (eventName, payload) => {
            if (eventName === 'token') {
              const chunk = payload.text || '';
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId ? { ...m, content: m.content + chunk } : m,
                ),
              );
            } else if (eventName === 'tool_start') {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId
                    ? {
                        ...m,
                        tools: [
                          ...(m.tools || []),
                          {
                            call_id: payload.call_id,
                            tool: payload.tool,
                            args: payload.args || {},
                            status: 'running',
                          },
                        ],
                      }
                    : m,
                ),
              );
            } else if (eventName === 'tool_end') {
              setMessages((prev) =>
                prev.map((m) => {
                  if (m.id !== assistantMsgId) return m;
                  const updated = (m.tools || []).map((t) =>
                    t.call_id === payload.call_id
                      ? {
                          ...t,
                          status: payload.status || 'ok',
                          error_code: payload.error_code || null,
                          duration_ms: payload.duration_ms,
                          summary: payload.summary || '',
                        }
                      : t,
                  );
                  return { ...m, tools: updated };
                }),
              );
            } else if (eventName === 'cart') {
              setCart(payload);
              setCartError(null);
            } else if (eventName === 'order_queue') {
              setOrderQueue(Array.isArray(payload.order_queue) ? payload.order_queue : []);
            } else if (eventName === 'next_order') {
              // Legacy fallback event when order_queue isn't emitted separately.
              if (!payload.next_order) {
                setOrderQueue((prev) => (prev.length <= 1 ? [] : prev));
              }
            } else if (eventName === 'suggestions') {
              const items = Array.isArray(payload.items) ? payload.items : [];
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantMsgId ? { ...m, suggestions: items } : m)),
              );
            } else if (eventName === 'preview') {
              sawNewPreview = true;
              setPendingPreview({
                confirmation_id: payload.confirmation_id,
                total: payload.total,
                expires_at: payload.expires_at,
                requires_high_value: Boolean(payload.requires_high_value_confirmation),
                high_value_step: 0,
              });
              setMessages((prev) =>
                prev.map((m) => {
                  if (m.id === assistantMsgId) {
                    return { ...m, preview: payload, previewStatus: 'active' };
                  }
                  if (m.preview && m.previewStatus === 'active') {
                    return { ...m, previewStatus: 'superseded' };
                  }
                  return m;
                }),
              );
            } else if (eventName === 'order') {
              sawOrderEvent = true;
              setPendingPreview(null);
              setMessages((prev) =>
                prev.map((m) =>
                  m.id !== assistantMsgId && m.preview && m.previewStatus === 'active'
                    ? { ...m, previewStatus: 'confirmed' }
                    : m,
                ),
              );
              refreshOrders();
              refreshCart();
            } else if (eventName === 'error') {
              sawErrorEvent = {
                code: payload.code || 'INTERNAL_ERROR',
                message: payload.message || 'Something went wrong.',
              };
            } else if (eventName === 'done') {
              if (payload.conversation_id) {
                syncConversationId(payload.conversation_id);
              }
            }
          },
        });

        if (sawErrorEvent) {
          if (isConfirmAction) {
            // Never allow auto-retry of "yes" / "no" — force checking order status first.
            setChatError({
              code: sawErrorEvent.code,
              message:
                'Something went wrong while confirming your order. Check your order status first before trying again.',
              allowRetry: false,
            });
            refreshOrders();
            refreshCart();
          } else {
            setChatError({ ...sawErrorEvent, allowRetry: true });
            setLastRetryMessage(text);
          }
        } else if (isConfirmAction && text.toLowerCase() === 'no' && !sawOrderEvent) {
          setPendingPreview(null);
          setMessages((prev) =>
            prev.map((m) =>
              m.preview && m.previewStatus === 'active'
                ? { ...m, previewStatus: 'cancelled' }
                : m,
            ),
          );
        } else if (isConfirmAction && text.toLowerCase() === 'yes' && !sawOrderEvent && !sawNewPreview) {
          // Likely high-value step 1 (backend asked for a second yes) — sync state safely.
          setPendingPreview((prev) =>
            prev && prev.requires_high_value ? { ...prev, high_value_step: 1 } : prev,
          );
        }

        // Remove empty assistant placeholder if backend emitted no text, tools, or preview.
        setMessages((prev) =>
          prev.filter(
            (m) =>
              m.id !== assistantMsgId ||
              m.content ||
              (m.tools && m.tools.length > 0) ||
              m.preview,
          ),
        );

        refreshConversations();
        if (!sawOrderEvent) {
          refreshCart();
        }
      } catch (err) {
        if (isConfirmAction) {
          // Never auto-retry "yes" / "no" after a network/server error.
          setChatError({
            code: err.code || 'INTERNAL_ERROR',
            message:
              'Connection interrupted while confirming. Please check your order status first before trying again.',
            allowRetry: false,
          });
          refreshOrders();
          refreshCart();
        } else {
          setChatError({
            code: err.code || 'INTERNAL_ERROR',
            message: err.message || 'Could not reach the server.',
            allowRetry: true,
          });
          setLastRetryMessage(text);
        }
        setMessages((prev) =>
          prev.filter(
            (m) =>
              m.id !== assistantMsgId ||
              m.content ||
              (m.tools && m.tools.length > 0) ||
              m.preview,
          ),
        );
      } finally {
        setSending(false);
      }
    },
    [sending, refreshConversations, refreshCart, refreshOrders],
  );

  const handleUpdateQty = async (dishId, nextQty) => {
    setCartBusy(true);
    setCartError(null);
    try {
      const updated =
        nextQty <= 0 ? await api.removeCartItem(dishId) : await api.updateCartItem(dishId, nextQty);
      setCart(updated);
      setPendingPreview(null);
      setMessages((prev) =>
        prev.map((m) =>
          m.preview && m.previewStatus === 'active' ? { ...m, previewStatus: 'superseded' } : m,
        ),
      );
    } catch (err) {
      setCartError({ code: err.code, message: err.message });
    } finally {
      setCartBusy(false);
    }
  };

  const handleRemoveItem = async (dishId) => {
    await handleUpdateQty(dishId, 0);
  };

  const handleRemoveActiveCart = async () => {
    setCartBusy(true);
    setCartError(null);
    try {
      const updated = await api.clearCart();
      setCart(updated);
      setPendingPreview(null);
      setQueueNotice(null);
      setMessages((prev) =>
        prev.map((m) =>
          m.preview && m.previewStatus === 'active' ? { ...m, previewStatus: 'superseded' } : m,
        ),
      );
    } catch (err) {
      setCartError({ code: err.code, message: err.message });
    } finally {
      setCartBusy(false);
    }
  };

  const handleRemoveQueued = async (restaurantId) => {
    const cid = conversationIdRef.current;
    if (!cid) {
      setOrderQueue((prev) => prev.filter((e) => e.restaurant_id !== restaurantId));
      return;
    }
    setCartBusy(true);
    setCartError(null);
    try {
      const data = await api.removeQueuedRestaurant(cid, restaurantId);
      setOrderQueue(Array.isArray(data.order_queue) ? data.order_queue : []);
    } catch (err) {
      setCartError({ code: err.code, message: err.message });
    } finally {
      setCartBusy(false);
    }
  };

  const handleCancelOrder = async (orderId) => {
    setCancellingId(orderId);
    setOrdersError(null);
    try {
      await api.cancelOrder(orderId);
      await refreshOrders();
    } catch (err) {
      setOrdersError({ code: err.code, message: err.message });
    } finally {
      setCancellingId(null);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    sendMessage(input);
  };

  const handleComposerKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage(input);
    }
  };

  const cartItemCount = (cart?.items || []).reduce((sum, it) => sum + (it.quantity || 0), 0);
  const activePreviewId = [...messages]
    .reverse()
    .find((m) => m.preview && m.previewStatus === 'active')?.id;
  const latestMessageId = messages.length > 0 ? messages[messages.length - 1].id : null;

  const mobileHeader = (
    <header className="flex shrink-0 items-center justify-between border-b border-borderline bg-canvas px-3 py-2.5 lg:hidden">
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => setDrawerOpen(true)}
          aria-label="Open navigation menu"
          className="rounded-full p-1.5 text-ink hover:bg-selected"
        >
          <Menu className="h-5 w-5" aria-hidden="true" />
        </button>
        <div className="flex items-center gap-2 font-semibold text-ink">
          <BrandMark className="h-6 w-6" />
          <span className="text-sm">Twiggy Genie</span>
        </div>
      </div>
      <button
        type="button"
        onClick={() => setSheetOpen(true)}
        className="inline-flex items-center gap-1.5 rounded-full border border-borderline bg-sidebar px-3 py-1 text-xs font-medium text-ink"
      >
        <ShoppingBag className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
        Cart {cartItemCount}
      </button>
    </header>
  );

  const railContent = (
    <div className="space-y-5">
      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">
          Live Cart
        </h2>
        <CartPanel
          cart={cart}
          orderQueue={orderQueue}
          loading={cartLoading}
          busy={cartBusy || sending}
          error={cartError}
          onUpdateQty={handleUpdateQty}
          onRemoveItem={handleRemoveItem}
          onRemoveActiveCart={handleRemoveActiveCart}
          onRemoveQueued={handleRemoveQueued}
          onPreview={() => {
            setSheetOpen(false);
            sendMessage('preview my order');
          }}
        />
      </section>

      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">
          Order Status
        </h2>
        <OrderStatusPanel
          orders={orders}
          loading={ordersLoading}
          cancellingId={cancellingId}
          error={ordersError}
          onCancelOrder={handleCancelOrder}
        />
      </section>
    </div>
  );

  return (
    <AppShell
      user={user}
      onLogout={onLogout}
      conversations={conversations}
      activeConversationId={conversationId}
      onNewOrder={handleNewOrder}
      onSelectConversation={handleSelectConversation}
      onDeleteConversation={handleDeleteConversation}
      drawerOpen={drawerOpen}
      onCloseDrawer={() => setDrawerOpen(false)}
      headerRight={mobileHeader}
    >
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Main chat column */}
        <main className="flex min-w-0 flex-1 flex-col">
          <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-6">
            <div className="mx-auto w-full max-w-[740px]">
              {queueNotice ? (
                <div className="mb-4">
                  <StatusBanner tone="warning" message={queueNotice} />
                </div>
              ) : null}
              {messages.length === 0 ? (
                <div className="flex min-h-[55vh] flex-col items-center justify-center text-center">
                  <BrandMark className="h-11 w-11" />
                  <h1 className="mt-4 text-2xl font-semibold text-ink sm:text-[28px]">
                    What are you craving in {user?.city}?
                  </h1>
                  <p className="mt-2 text-sm text-muted">
                    {formatDietLabel(user?.diet)}
                    {user?.allergens?.length
                      ? ` · No ${user.allergens.map(formatAllergenLabel).join(', ')}`
                      : ''}
                    {` · Soft budget Rs ${user?.budget}`}
                  </p>
                  <div className="mt-6 flex flex-wrap justify-center gap-2">
                    {SUGGESTIONS.map((s) => (
                      <button
                        key={s}
                        type="button"
                        disabled={sending}
                        onClick={() => sendMessage(s)}
                        className="rounded-full border border-borderline bg-canvas px-4 py-2 text-sm text-ink transition hover:bg-selected disabled:opacity-50"
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="space-y-5" aria-live="polite">
                  {messages.map((msg) => {
                    if (msg.role === 'user') {
                      return (
                        <div key={msg.id} className="flex justify-end">
                          <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-[18px] bg-selected px-4 py-2.5 text-[15px] leading-[23px] text-ink">
                            {msg.content}
                          </div>
                        </div>
                      );
                    }
                    return (
                      <div key={msg.id} className="flex min-w-0 flex-col items-start">
                        <ToolTrace tools={msg.tools} />
                        {msg.content ? (
                          <div className="max-w-full whitespace-pre-wrap break-words text-[15px] leading-[23px] text-ink">
                            {msg.content}
                          </div>
                        ) : sending && msg.id === messages[messages.length - 1]?.id ? (
                          <div className="inline-flex items-center gap-2 text-sm text-muted">
                            <Loader2 className="h-4 w-4 animate-spin text-accent" aria-hidden="true" />
                            Thinking…
                          </div>
                        ) : null}
                        {msg.preview ? (
                          <PreviewCard
                            preview={msg.preview}
                            isActive={msg.id === activePreviewId}
                            status={msg.previewStatus}
                            highValueStep={
                              pendingPreview?.confirmation_id === msg.preview.confirmation_id
                                ? pendingPreview.high_value_step || 0
                                : 0
                            }
                            disabled={sending}
                            onConfirm={() => sendMessage('yes', { isConfirmAction: true })}
                            onCancel={() => sendMessage('no', { isConfirmAction: true })}
                          />
                        ) : null}
                        {msg.id === latestMessageId &&
                        Array.isArray(msg.suggestions) &&
                        msg.suggestions.length > 0 &&
                        !(msg.preview && msg.id === activePreviewId) ? (
                          <div className="mt-2.5 flex flex-wrap gap-2">
                            {msg.suggestions.map((label) => (
                              <button
                                key={label}
                                type="button"
                                disabled={sending}
                                onClick={() => sendMessage(label)}
                                className="rounded-full border border-borderline bg-canvas px-3.5 py-1.5 text-xs font-medium text-ink transition hover:bg-selected disabled:cursor-not-allowed disabled:opacity-50"
                              >
                                {label}
                              </button>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              )}

              {chatError ? (
                <div className="mt-4">
                  <StatusBanner
                    tone={chatError.code === 'RATE_LIMITED' ? 'warning' : 'error'}
                    code={chatError.code}
                    message={
                      chatError.code === 'RATE_LIMITED' && chatError.allowRetry
                        ? 'Genie hit the Groq free-plan rate limit right now. Your cart is safe — wait a few seconds and tap Retry.'
                        : chatError.message
                    }
                    onRetry={
                      chatError.allowRetry && lastRetryMessage
                        ? () => sendMessage(lastRetryMessage)
                        : undefined
                    }
                    retryDisabled={sending}
                  />
                </div>
              ) : null}
            </div>
          </div>

          {/* Composer */}
          <div className="shrink-0 border-t border-borderline bg-canvas px-4 py-3">
            <form
              onSubmit={handleSubmit}
              className="mx-auto flex w-full max-w-[740px] items-end gap-2 rounded-[24px] border border-borderline bg-canvas px-3 py-2 shadow-composer focus-within:border-accent"
            >
              <textarea
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleComposerKeyDown}
                disabled={sending}
                placeholder="Ask Twiggy Genie to order..."
                aria-label="Message Twiggy Genie"
                className="max-h-28 min-h-[24px] flex-1 resize-none bg-transparent px-1 py-1 text-[15px] text-ink placeholder:text-muted focus:outline-none disabled:opacity-60"
              />
              <button
                type="submit"
                disabled={sending || !input.trim()}
                aria-label="Send message"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accent text-white transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
              >
                {sending ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <ArrowUp className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            </form>
          </div>

          {/* Mobile tappable cart summary bar */}
          <button
            type="button"
            onClick={() => setSheetOpen(true)}
            className="flex shrink-0 items-center justify-between border-t border-borderline bg-sidebar px-4 py-2.5 text-sm font-medium text-ink lg:hidden"
          >
            <span>
              Cart ({cartItemCount})
              {cart && !cart.is_empty ? ` · Rs ${cart.total}` : ''}
              {orderQueue.length > 0 ? ` · ${orderQueue.length} waiting` : ''}
            </span>
            <span className="text-xs text-accent">
              {orders[0] && !isTerminalOrderStatus(orders[0].status) ? 'Track order' : 'View'}
            </span>
          </button>
        </main>

        {/* Desktop right rail */}
        <aside className="hidden w-[340px] shrink-0 overflow-y-auto border-l border-borderline bg-canvas p-4 lg:block">
          {railContent}
        </aside>
      </div>

      {/* Mobile bottom sheet */}
      {sheetOpen ? (
        <div
          className="fixed inset-0 z-40 flex flex-col justify-end lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Cart and order status"
        >
          <button
            type="button"
            aria-label="Close cart sheet"
            className="fixed inset-0 bg-ink/30"
            onClick={() => setSheetOpen(false)}
          />
          <div className="relative z-10 max-h-[80vh] overflow-y-auto rounded-t-3xl bg-canvas p-4 shadow-sheet">
            <div className="mb-3 flex items-center justify-between">
              <div className="h-1 w-10 rounded-full bg-borderline" aria-hidden="true" />
              <button
                type="button"
                onClick={() => setSheetOpen(false)}
                aria-label="Close cart panel"
                className="rounded-full p-1.5 text-muted hover:bg-selected"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            {railContent}
          </div>
        </div>
      ) : null}
      {/* Inline confirmation dialog for New order / Delete chat with active cart or queue */}
      {confirmClearAction ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Clear waiting queue"
        >
          <button
            type="button"
            aria-label="Cancel dialog"
            className="fixed inset-0 bg-ink/30"
            onClick={() => setConfirmClearAction(null)}
          />
          <div className="relative z-10 w-full max-w-sm rounded-2xl border border-borderline bg-canvas p-5 shadow-sheet">
            <h2 className="text-base font-semibold text-ink">
              {confirmClearAction.type === 'delete' ? 'Delete this chat?' : 'Start a new order?'}
            </h2>
            <p className="mt-2 text-sm text-muted">
              {orderQueue.length > 0
                ? 'Your waiting queue will be cleared.'
                : 'You still have items in your active cart.'}{' '}
              {hasActiveCartItems
                ? 'What would you like to do with your active cart?'
                : 'Do you want to continue?'}
            </p>
            <div className="mt-4 flex flex-col gap-2">
              {hasActiveCartItems ? (
                <>
                  <button
                    type="button"
                    onClick={() => executeClearChoice({ clearCart: true })}
                    className="w-full rounded-full bg-danger px-4 py-2 text-sm font-medium text-white hover:opacity-90"
                  >
                    Clear cart &amp; queue
                  </button>
                  <button
                    type="button"
                    onClick={() => executeClearChoice({ clearCart: false })}
                    className="w-full rounded-full border border-borderline bg-canvas px-4 py-2 text-sm font-medium text-ink hover:bg-selected"
                  >
                    Keep cart, clear queue
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  onClick={() => executeClearChoice({ clearCart: false })}
                  className="w-full rounded-full bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover"
                >
                  Clear queue &amp; continue
                </button>
              )}
              <button
                type="button"
                onClick={() => setConfirmClearAction(null)}
                className="w-full rounded-full px-4 py-2 text-sm font-medium text-muted hover:bg-selected"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
