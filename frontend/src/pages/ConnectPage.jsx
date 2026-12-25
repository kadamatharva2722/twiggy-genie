import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Check, Copy, Loader2, Menu, Trash2 } from 'lucide-react';
import AppShell from '../components/AppShell';
import BrandMark from '../components/BrandMark';
import StatusBanner from '../components/StatusBanner';
import { api } from '../lib/api';

export default function ConnectPage({ user, onLogout }) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [tokens, setTokens] = useState([]);
  const [loading, setLoading] = useState(true);
  const [label, setLabel] = useState('');
  const [creating, setCreating] = useState(false);
  const [revokingId, setRevokingId] = useState(null);
  // Raw bearer token lives strictly in component memory — never localStorage/sessionStorage.
  const [newToken, setNewToken] = useState(null);
  const [copiedKey, setCopiedKey] = useState(null);
  const [activeTab, setActiveTab] = useState('claude');
  const [error, setError] = useState(null);

  const mcpUrl = `${window.location.origin}/mcp`;

  const loadTokens = useCallback(async () => {
    try {
      const data = await api.listTokens();
      setTokens(data.tokens || []);
      setError(null);
    } catch (err) {
      setError({ code: err.code, message: err.message });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadTokens();
    return () => {
      setNewToken(null);
    };
  }, [loadTokens]);

  const copyText = async (text, key) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(null), 2000);
    } catch {
      // Clipboard API unavailable
    }
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    if (creating || !label.trim()) return;
    setError(null);
    setCreating(true);
    try {
      const data = await api.createToken(label.trim());
      setNewToken(data.token);
      setLabel('');
      await loadTokens();
    } catch (err) {
      setError({ code: err.code, message: err.message });
    } finally {
      setCreating(false);
    }
  };

  const handleRevoke = async (tokenId) => {
    setRevokingId(tokenId);
    setError(null);
    try {
      await api.revokeToken(tokenId);
      await loadTokens();
    } catch (err) {
      setError({ code: err.code, message: err.message });
    } finally {
      setRevokingId(null);
    }
  };

  const snippets = {
    claude: JSON.stringify(
      {
        mcpServers: {
          'twiggy-genie': {
            url: mcpUrl,
            headers: {
              Authorization: 'Bearer <YOUR_TOKEN>',
            },
          },
        },
      },
      null,
      2,
    ),
    cursor: JSON.stringify(
      {
        mcpServers: {
          'twiggy-genie': {
            type: 'http',
            url: mcpUrl,
            headers: {
              Authorization: 'Bearer <YOUR_TOKEN>',
            },
          },
        },
      },
      null,
      2,
    ),
    inspector: `Transport: Streamable HTTP\nURL: ${mcpUrl}\nHeader: Authorization: Bearer <YOUR_TOKEN>`,
  };

  const mobileHeader = (
    <header className="flex shrink-0 items-center gap-2 border-b border-borderline bg-canvas px-3 py-2.5 lg:hidden">
      <button
        type="button"
        onClick={() => setDrawerOpen(true)}
        aria-label="Open navigation menu"
        className="rounded-full p-1.5 text-ink hover:bg-selected"
      >
        <Menu className="h-5 w-5" aria-hidden="true" />
      </button>
      <BrandMark className="h-6 w-6" />
      <span className="text-sm font-semibold text-ink">Connect AI app</span>
    </header>
  );

  return (
    <AppShell
      user={user}
      onLogout={onLogout}
      drawerOpen={drawerOpen}
      onCloseDrawer={() => setDrawerOpen(false)}
      headerRight={mobileHeader}
    >
      <main className="min-h-0 flex-1 overflow-y-auto px-4 py-6">
        <div className="mx-auto w-full max-w-[680px] space-y-6">
          <div>
            <h1 className="text-xl font-semibold text-ink">Connect AI app</h1>
            <p className="mt-1 text-sm text-muted">
              Connect Claude Desktop, Cursor, or MCP Inspector directly to your Twiggy Genie account.
            </p>
          </div>

          {error ? (
            <StatusBanner tone="error" code={error.code} message={error.message} />
          ) : null}

          {/* Remote MCP URL */}
          <section className="rounded-2xl border border-borderline bg-canvas p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-muted">
              Remote MCP endpoint (Streamable HTTP)
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <code className="min-w-0 flex-1 break-all rounded-xl bg-sidebar px-3 py-2 font-mono text-xs text-ink">
                {mcpUrl}
              </code>
              <button
                type="button"
                onClick={() => copyText(mcpUrl, 'url')}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-borderline bg-canvas px-3 py-1.5 text-xs font-medium text-ink hover:bg-selected"
              >
                {copiedKey === 'url' ? (
                  <Check className="h-3.5 w-3.5 text-ok" aria-hidden="true" />
                ) : (
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                {copiedKey === 'url' ? 'Copied' : 'Copy'}
              </button>
            </div>
          </section>

          {/* Generate token */}
          <section className="rounded-2xl border border-borderline bg-canvas p-4">
            <h2 className="text-sm font-semibold text-ink">Personal MCP tokens</h2>
            <form onSubmit={handleCreate} className="mt-3 flex flex-wrap gap-2">
              <input
                type="text"
                required
                maxLength={60}
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="e.g. Claude Desktop"
                aria-label="Token label"
                className="min-w-[180px] flex-1 rounded-full border border-borderline px-4 py-2 text-sm text-ink placeholder:text-muted"
              />
              <button
                type="submit"
                disabled={creating || !label.trim()}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50"
              >
                {creating ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : null}
                Generate token
              </button>
            </form>

            {newToken ? (
              <div className="mt-4 rounded-2xl border border-warn/35 bg-warn-soft p-3.5">
                <div className="flex items-start gap-2 text-xs font-medium text-warn">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>This token is shown only once. Store it safely.</span>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <code className="min-w-0 flex-1 break-all rounded-xl border border-warn/25 bg-canvas px-3 py-2 font-mono text-xs text-ink">
                    {newToken}
                  </code>
                  <button
                    type="button"
                    onClick={() => copyText(newToken, 'token')}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-warn/30 bg-canvas px-3 py-1.5 text-xs font-medium text-ink hover:bg-selected"
                  >
                    {copiedKey === 'token' ? (
                      <Check className="h-3.5 w-3.5 text-ok" aria-hidden="true" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                    {copiedKey === 'token' ? 'Copied' : 'Copy'}
                  </button>
                  <button
                    type="button"
                    onClick={() => setNewToken(null)}
                    className="rounded-full px-2.5 py-1.5 text-xs font-medium text-muted hover:bg-selected"
                  >
                    Dismiss
                  </button>
                </div>
              </div>
            ) : null}

            <div className="mt-4">
              {loading ? (
                <div className="h-16 animate-pulse rounded-xl bg-selected" />
              ) : tokens.length === 0 ? (
                <p className="rounded-xl border border-dashed border-borderline bg-sidebar px-3 py-4 text-center text-xs text-muted">
                  No AI app tokens created. Generate one to connect Claude Desktop or Cursor.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[420px] text-left text-xs">
                    <thead>
                      <tr className="border-b border-borderline text-muted">
                        <th className="py-2 pr-2 font-medium">Label</th>
                        <th className="py-2 pr-2 font-medium">Expires</th>
                        <th className="py-2 pr-2 font-medium">Status</th>
                        <th className="py-2 text-right font-medium">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-borderline">
                      {tokens.map((t) => {
                        const revoked = Boolean(t.revoked_at);
                        const expired = new Date(t.expires_at).getTime() <= Date.now();
                        const statusText = revoked ? 'Revoked' : expired ? 'Expired' : 'Active';
                        return (
                          <tr key={t.id}>
                            <td className="py-2.5 pr-2 font-medium text-ink">{t.label}</td>
                            <td className="py-2.5 pr-2 text-muted">
                              {new Date(t.expires_at).toLocaleDateString()}
                            </td>
                            <td className="py-2.5 pr-2">
                              <span
                                className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${
                                  statusText === 'Active'
                                    ? 'bg-ok-soft text-ok'
                                    : 'bg-selected text-muted'
                                }`}
                              >
                                {statusText}
                              </span>
                            </td>
                            <td className="py-2.5 text-right">
                              {statusText === 'Active' ? (
                                <button
                                  type="button"
                                  disabled={revokingId === t.id}
                                  onClick={() => handleRevoke(t.id)}
                                  className="inline-flex items-center gap-1 rounded-full border border-danger/30 bg-danger-soft px-2.5 py-1 text-[11px] font-medium text-danger hover:bg-danger/10 disabled:opacity-50"
                                >
                                  <Trash2 className="h-3 w-3" aria-hidden="true" />
                                  Revoke
                                </button>
                              ) : (
                                <span className="text-muted">—</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>

          {/* Setup steps */}
          <section className="rounded-2xl border border-borderline bg-canvas p-4">
            <h2 className="text-sm font-semibold text-ink">Setup steps</h2>
            <div className="mt-3 flex flex-wrap gap-2">
              {[
                { id: 'claude', label: 'Claude Desktop' },
                { id: 'cursor', label: 'Cursor' },
                { id: 'inspector', label: 'MCP Inspector' },
              ].map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`rounded-full border px-3.5 py-1 text-xs font-medium transition ${
                    activeTab === tab.id
                      ? 'border-accent bg-accent text-white'
                      : 'border-borderline bg-canvas text-ink hover:bg-selected'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
            <div className="relative mt-3">
              <pre className="overflow-x-auto rounded-xl border border-borderline bg-sidebar p-3.5 font-mono text-xs text-ink">
                {snippets[activeTab]}
              </pre>
              <button
                type="button"
                onClick={() => copyText(snippets[activeTab], 'snippet')}
                className="mt-2 inline-flex items-center gap-1.5 rounded-full border border-borderline bg-canvas px-3 py-1 text-xs font-medium text-ink hover:bg-selected"
              >
                {copiedKey === 'snippet' ? (
                  <Check className="h-3.5 w-3.5 text-ok" aria-hidden="true" />
                ) : (
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                {copiedKey === 'snippet' ? 'Copied' : 'Copy snippet'}
              </button>
            </div>
          </section>
        </div>
      </main>
    </AppShell>
  );
}
