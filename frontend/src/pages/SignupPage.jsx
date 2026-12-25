import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import BrandMark from '../components/BrandMark';
import StatusBanner from '../components/StatusBanner';
import { api } from '../lib/api';
import { ALLERGENS, CITIES, DIETS } from '../lib/constants';

export default function SignupPage({ onAuthenticated }) {
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [city, setCity] = useState(CITIES[0]);
  const [address, setAddress] = useState('');
  const [diet, setDiet] = useState('veg');
  const [allergens, setAllergens] = useState([]);
  const [budget, setBudget] = useState('500');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  const toggleAllergen = (value) => {
    setAllergens((prev) =>
      prev.includes(value) ? prev.filter((a) => a !== value) : [...prev, value],
    );
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (submitting) return;
    setError(null);
    const parsedBudget = Number(budget);
    if (!Number.isInteger(parsedBudget) || parsedBudget < 1 || parsedBudget > 100000) {
      setError({ code: 'INVALID_INPUT', message: 'Budget must be a whole number between 1 and 100000.' });
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        name: name.trim(),
        email: email.trim(),
        password,
        city,
        diet,
        allergens,
        budget: parsedBudget,
      };
      if (address.trim()) {
        payload.address = address.trim();
      }
      const data = await api.signup(payload);
      onAuthenticated(data.user);
      navigate('/', { replace: true });
    } catch (err) {
      setError({ code: err.code, message: err.message });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-dvh items-center justify-center bg-sidebar px-4 py-8">
      <div className="w-full max-w-[480px] rounded-2xl border border-borderline bg-canvas p-6 sm:p-8">
        <div className="mb-6 flex flex-col items-center text-center">
          <BrandMark className="h-10 w-10" />
          <h1 className="mt-3 text-xl font-semibold text-ink">Create your account</h1>
          <p className="mt-1 text-sm text-muted">
            Set your city, diet, and allergens once — enforced on every order.
          </p>
        </div>

        {error ? (
          <div className="mb-4">
            <StatusBanner
              tone={error.code === 'RATE_LIMITED' ? 'warning' : 'error'}
              code={error.code}
              message={error.message}
            />
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="signup-name" className="mb-1 block text-xs font-medium text-ink">
                Name
              </label>
              <input
                id="signup-name"
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-xl border border-borderline px-3 py-2 text-sm text-ink"
                placeholder="Asha"
              />
            </div>

            <div>
              <label htmlFor="signup-city" className="mb-1 block text-xs font-medium text-ink">
                City
              </label>
              <select
                id="signup-city"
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
            <label htmlFor="signup-email" className="mb-1 block text-xs font-medium text-ink">
              Email
            </label>
            <input
              id="signup-email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full rounded-xl border border-borderline px-3 py-2 text-sm text-ink"
              placeholder="you@example.com"
            />
          </div>

          <div>
            <label htmlFor="signup-password" className="mb-1 block text-xs font-medium text-ink">
              Password <span className="font-normal text-muted">(min 8 characters)</span>
            </label>
            <input
              id="signup-password"
              type="password"
              required
              minLength={8}
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-xl border border-borderline px-3 py-2 text-sm text-ink"
              placeholder="At least 8 characters"
            />
          </div>

          <div>
            <label htmlFor="signup-address" className="mb-1 block text-xs font-medium text-ink">
              Delivery address <span className="font-normal text-muted">(optional)</span>
            </label>
            <input
              id="signup-address"
              type="text"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              className="w-full rounded-xl border border-borderline px-3 py-2 text-sm text-ink"
              placeholder={`Defaults to ${city} centre`}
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
            <div className="mb-1.5 text-xs font-medium text-ink">
              Allergens to block <span className="font-normal text-muted">(optional)</span>
            </div>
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
            <label htmlFor="signup-budget" className="mb-1 block text-xs font-medium text-ink">
              Default budget (Rs){' '}
              <span className="font-normal text-muted">(warning only)</span>
            </label>
            <input
              id="signup-budget"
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
            disabled={submitting}
            className="flex w-full items-center justify-center gap-2 rounded-full bg-accent px-4 py-2.5 text-sm font-medium text-white transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : null}
            {submitting ? 'Creating account...' : 'Create account'}
          </button>
        </form>

        <p className="mt-5 text-center text-sm text-muted">
          Already have an account?{' '}
          <Link to="/login" className="font-medium text-accent hover:underline">
            Log in
          </Link>
        </p>
      </div>
    </div>
  );
}
