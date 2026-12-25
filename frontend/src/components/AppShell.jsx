import { useEffect } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  LogOut,
  MessageSquarePlus,
  MessageSquareText,
  PlugZap,
  Trash2,
  UserCircle2,
  X,
} from 'lucide-react';
import BrandMark from './BrandMark';
import { formatAllergenLabel, formatDietLabel, formatRelativeTime } from '../lib/constants';

export default function AppShell({
  user,
  onLogout,
  conversations = [],
  activeConversationId = null,
  onNewOrder,
  onSelectConversation,
  onDeleteConversation,
  drawerOpen = false,
  onCloseDrawer,
  headerRight = null,
  children,
}) {
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    if (!drawerOpen) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onCloseDrawer?.();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [drawerOpen, onCloseDrawer]);

  const navItems = [
    { to: '/', label: 'Chat', icon: MessageSquareText },
    { to: '/profile', label: 'Profile', icon: UserCircle2 },
    { to: '/connect', label: 'Connect AI app', icon: PlugZap },
  ];

  const initials = (user?.name || 'U')
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() || '')
    .join('');

  const sidebarContent = (
    <div className="flex h-full w-[260px] flex-col bg-sidebar text-ink">
      <div className="flex items-center justify-between px-4 py-4">
        <Link to="/" onClick={onCloseDrawer} className="flex items-center gap-2.5 font-semibold">
          <BrandMark />
          <span className="text-[15px] tracking-tight">Twiggy Genie</span>
        </Link>
        {onCloseDrawer ? (
          <button
            type="button"
            onClick={onCloseDrawer}
            aria-label="Close navigation menu"
            className="rounded-full p-1.5 text-muted hover:bg-selected lg:hidden"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        ) : null}
      </div>

      <div className="px-3">
        <button
          type="button"
          onClick={() => {
            onCloseDrawer?.();
            if (onNewOrder) {
              onNewOrder();
            } else {
              navigate('/');
            }
          }}
          className="flex w-full items-center justify-center gap-2 rounded-full border border-borderline bg-canvas px-4 py-2 text-sm font-medium text-ink transition hover:bg-selected"
        >
          <MessageSquarePlus className="h-4 w-4 text-accent" aria-hidden="true" />
          New order
        </button>
      </div>

      <nav className="mt-4 space-y-1 px-2" aria-label="Primary">
        {navItems.map(({ to, label, icon: Icon }) => {
          const active = location.pathname === to;
          return (
            <Link
              key={to}
              to={to}
              onClick={onCloseDrawer}
              className={`flex items-center gap-2.5 rounded-[10px] px-3 py-2 text-sm font-medium transition ${
                active ? 'bg-selected text-ink' : 'text-muted hover:bg-selected hover:text-ink'
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{label}</span>
            </Link>
          );
        })}
      </nav>

      {onSelectConversation ? (
        <div className="mt-5 flex min-h-0 flex-1 flex-col px-2">
          <div className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted">
            Chat history
          </div>
          <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto pb-2">
            {conversations.length === 0 ? (
              <p className="px-3 py-2 text-xs text-muted">
                Your past order chats will appear here.
              </p>
            ) : (
              conversations.map((conv) => {
                const active = conv.id === activeConversationId;
                return (
                  <div
                    key={conv.id}
                    className={`group flex items-center gap-1 rounded-[10px] px-2 py-1.5 transition ${
                      active ? 'bg-selected text-ink' : 'text-ink hover:bg-selected'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        onCloseDrawer?.();
                        onSelectConversation(conv.id);
                      }}
                      className="min-w-0 flex-1 text-left"
                    >
                      <div className="truncate text-xs font-medium">{conv.title}</div>
                      <div className="text-[11px] text-muted">
                        {formatRelativeTime(conv.updated_at)}
                      </div>
                    </button>
                    {onDeleteConversation ? (
                      <button
                        type="button"
                        aria-label={`Delete conversation ${conv.title}`}
                        onClick={() => onDeleteConversation(conv.id)}
                        className="shrink-0 rounded-full p-1 text-muted opacity-70 hover:bg-danger-soft hover:text-danger hover:opacity-100"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    ) : null}
                  </div>
                );
              })
            )}
          </div>
        </div>
      ) : (
        <div className="flex-1" />
      )}

      <div className="border-t border-borderline p-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent">
            {initials}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-semibold text-ink">
              {user?.name} · {user?.city}
            </div>
            <div className="truncate text-[11px] text-muted">
              {formatDietLabel(user?.diet)}
              {user?.allergens?.length
                ? ` · No ${user.allergens.map(formatAllergenLabel).join(', ')}`
                : ''}
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={onLogout}
          className="mt-2.5 flex w-full items-center justify-center gap-1.5 rounded-full border border-borderline bg-canvas px-3 py-1.5 text-xs font-medium text-ink transition hover:bg-selected"
        >
          <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
          Log out
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-canvas">
      {/* Desktop sidebar */}
      <aside className="hidden shrink-0 border-r border-borderline lg:block">
        {sidebarContent}
      </aside>

      {/* Mobile slide-over drawer */}
      {drawerOpen ? (
        <div className="fixed inset-0 z-40 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
          <button
            type="button"
            aria-label="Close navigation backdrop"
            className="fixed inset-0 bg-ink/30"
            onClick={onCloseDrawer}
          />
          <aside className="relative z-10 h-full border-r border-borderline shadow-xl">
            {sidebarContent}
          </aside>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        {headerRight}
        {children}
      </div>
    </div>
  );
}
