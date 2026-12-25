import { useEffect, useState } from 'react';
import { Loader2, Menu, ShieldAlert } from 'lucide-react';
import AppShell from '../components/AppShell';
import BrandMark from '../components/BrandMark';
import StatusBanner from '../components/StatusBanner';
import { api } from '../lib/api';
import { ALLERGENS, CITIES, DIETS } from '../lib/constants';

export default function ProfilePage({ user, onUserUpdated, onLogout }) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [name, setName] = useState(user?.name || '');
  const [city, setCity] = useState(user?.city || CITIES[0]);
  const [address, setAddress] = useState(user?.address || '');
  const [diet, setDiet] = useState(user?.diet || 'veg');
  const [allergens, setAllergens] = useState(user?.allergens || []);
  const [budget, setBudget] = useState(String(user?.budget ?? 500));
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState(null);

  useEffect(() => {
    setName(user?.name || '');
    setCity(user?.city || CITIES[0]);
    setAddress(user?.address || '');
    setDiet(user?.diet || 'veg');
    setAllergens(user?.allergens || []);
    setBudget(String(user?.budget ?? 500));
  }, [user]);

  const dirty =
    name.trim() !== (user?.name || '') ||
    city !== (user?.city || '') ||
    address.trim() !== (user?.address || '') ||
    diet !== (user?.diet || '') ||
    Number(budget) !== (user?.budget ?? 0) ||
    [...allergens].sort().join(',') !== [...(user?.allergens || [])].sort().join(',');

  const toggleAllergen = (value) => {
    setAllergens((prev) =>
      prev.includes(value) ? prev.filter((a) => a !== value) : [...prev, value],
    );
  };

  const handleSave = async (e) => {
    e.preventDefault();
    if (saving || !dirty) return;
    setNotice(null);
    const parsedBudget = Number(budget);
    if (!Number.isInteger(parsedBudget) || parsedBudget < 1 || parsedBudget > 100000) {
      setNotice({
        tone: 'error',
        code: 'INVALID_INPUT',
        message: 'Budget must be a whole number between 1 and 100000.',
      });
      return;
    }

    setSaving(true);
    try {
      const data = await api.updateProfile({
        name: name.trim(),
        city,
        address: address.trim(),
        diet,
        allergens,
        budget: parsedBudget,
      });
      onUserUpdated(data.user);
      setNotice({ tone: 'success', message: 'Profile saved.' });
    } catch (err) {
      setNotice({ tone: 'error', code: err.code, message: err.message });
    } finally {
      setSaving(false);
    }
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
      <span className="text-sm font-semibold text-ink">Profile</span>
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
        <div className="mx-auto w-full max-w-[560px]">
          <h1 className="text-xl font-semibold text-ink">Profile</h1>
          <p className="mt-1 text-sm text-muted">
            AI assistants over MCP cannot edit your profile or delivery address.
          </p>

          <div className="mt-4 flex items-start gap-2 rounded-2xl border border-borderline bg-sidebar px-3.5 py-2.5 text-xs text-muted">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
            <span>
              Your diet and allergens are strictly enforced on every add, preview, and order.
              Default budget is warning-only — budgets stated in a chat request are hard limits.
            </span>
          </div>

          {notice ? (
            <div className="mt-4">
              <StatusBanner
                tone={notice.tone}
                code={notice.code}
                message={notice.message}
              />
            </div>
          ) : null}

          <form
            onSubmit={handleSave}
            className="mt-5 space-y-4 rounded-2xl border border-borderline bg-canvas p-5"
          >
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="prof-name" className="mb-1 block text-xs font-medium text-ink">
                  Name
                </label>
                <input
                  id="prof-name"
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="w-full rounded-xl border border-borderline px-3 py-2 text-sm text-ink"
                />
              </div>

              <div>
                <label htmlFor="prof-city" className="mb-1 block text-xs font-medium text-ink">
                  City
                </label>
                <select
                  id="prof-city"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  className="w-full rounded-xl border border-borderline bg-canvas px-3 py-2 text-sm text-ink"
                >
                  {CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label htmlFor="prof-address" className="mb-1 block text-xs font-medium text-ink">
                Delivery address
              </label>
              <input
                id="prof-address"
                type="text"
                required
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                className="w-full rounded-xl border border-borderline px-3 py-2 text-sm text-ink"
              />
            </div>

            <div>
              <div className="mb-1.5 text-xs font-medium text-ink">Diet</div>
              <div className="flex flex-wrap gap-2">
                {DIETS.map((d) => {
                  const selected = diet === d.value;
                  return (
                    <button
                      key={d.value}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => setDiet(d.value)}
                      className={`rounded-full border px-3.5 py-1.5 text-xs font-medium transition ${
                        selected
                          ? 'border-accent bg-accent text-white'
                          : 'border-borderline bg-canvas text-ink hover:bg-selected'
                      }`}
                    >
                      {d.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <div className="mb-1.5 text-xs font-medium text-ink">Allergens</div>
              <div className="flex flex-wrap gap-2">
                {ALLERGENS.map((a) => {
                  const selected = allergens.includes(a.value);
                  return (
                    <button
                      key={a.value}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => toggleAllergen(a.value)}
                      className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                        selected
                          ? 'border-danger bg-danger-soft text-danger'
                          : 'border-borderline bg-canvas text-ink hover:bg-selected'
                      }`}
                    >
                      {a.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <label htmlFor="prof-budget" className="mb-1 block text-xs font-medium text-ink">
                Default budget (Rs){' '}
                <span className="font-normal text-muted">(warning only)</span>
              </label>
              <input
                id="prof-budget"
                type="number"
                min={1}
                max={100000}
                step={1}
                required
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="w-full rounded-xl border border-borderline px-3 py-2 text-sm text-ink"
              />
            </div>

            <button
              type="submit"
              disabled={!dirty || saving}
              className="inline-flex items-center justify-center gap-2 rounded-full bg-accent px-5 py-2 text-sm font-medium text-white transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50"
            >
              {saving ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : null}
              {saving ? 'Saving...' : 'Save changes'}
            </button>
          </form>
        </div>
      </main>
    </AppShell>
  );
}
