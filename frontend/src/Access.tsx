import { useState, useEffect, type FormEvent } from 'react';
import type { Role, User } from './model';

const roles: Role[] = ['viewer', 'operator', 'admin'];

// Keep credentials out of browser storage. The browser sends the HttpOnly cookie.
export async function api(path: string, method = 'GET', body?: object) {
  const r = await fetch('/api/' + path, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-OpsPilot': '1' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(10000),
    cache: 'no-store',
  });
  if (r.status === 401 && path !== 'login')
    window.dispatchEvent(new Event('signed-out'));
  const result = await r.json();
  if (!r.ok)
    throw new Error(
      typeof result.detail === 'string' ? result.detail : 'Request failed',
    );
  return result;
}

export function Access({
  children,
}: {
  children: (user: User) => React.ReactNode;
}) {
  const [user, setUser] = useState<User | null>(null);
  const [busy, setBusy] = useState(true);
  const [setup, setSetup] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const clear = () => {
      setUser(null);
      setError('Please sign in again.');
    };
    window.addEventListener('signed-out', clear);
    api('session')
      .then((u) => {
        setError('');
        if (u.setup) setSetup(true);
        else setUser(u);
      })
      .catch((e) => {
        if (e.message !== 'Sign in required')
          setError('Cannot reach the server. Refresh to retry.');
        else setError('');
      })
      .finally(() => setBusy(false));
    return () => window.removeEventListener('signed-out', clear);
  }, []);
  useEffect(() => {
    if (!user) return;
    const timer = setTimeout(
      () => {
        setUser(null);
        setError('Session expired. Please sign in again.');
      },
      Math.max(0, user.expires * 1000 - Date.now()),
    );
    // Detect revoked or replaced sessions even on the non-polling demo.
    const check = async () => {
      try {
        const u = await api('session');
        if (u.username !== user.username || u.role !== user.role) setUser(null);
      } catch {
        /* A 401 already clears protected views. */
      }
    };
    const interval = setInterval(check, 30000);
    window.addEventListener('focus', check);
    return () => {
      clearTimeout(timer);
      clearInterval(interval);
      window.removeEventListener('focus', check);
    };
  }, [user]);
  async function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      setUser(
        await api(
          'login',
          'POST',
          Object.fromEntries(new FormData(e.currentTarget)),
        ),
      );
      setSetup(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (user) return <>{children(user)}</>;
  return (
    <main className="signin">
      <form className="panel access" onSubmit={login}>
        <div className="brand">
          <span className="logo">◈</span> OpsPilot
        </div>
        <h1>Sign in</h1>
        {setup && (
          <div className="runbook">
            First use · Create an administrator in a second terminal from the
            repository root, then sign in here.
            <code>.\.venv\Scripts\python.exe -m backend.auth</code>For the
            Linux lab, use <code>python -m backend.auth --lab</code>
          </div>
        )}
        <label>
          Username
          <input name="username" autoComplete="username" required />
        </label>
        <label>
          Password
          <input
            type="password"
            name="password"
            autoComplete="current-password"
            required
          />
        </label>
        {error && (
          <div role="alert" className="error">
            {error}
          </div>
        )}
        <button className="primary" disabled={busy}>
          Sign in
        </button>
      </form>
    </main>
  );
}

type Account = { username: string; role: Role; enabled: number };
export function Users({ user }: { user: User }) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function refresh() {
    setAccounts(await api('users'));
  }
  useEffect(() => {
    refresh().catch((e) => setError(e.message));
  }, []);
  async function save(body: object, account?: Account, form?: HTMLFormElement) {
    setError('');
    setBusy(true);
    try {
      if (account)
        await api('users/' + account.username, 'PATCH', {
          role: account.role,
          enabled: !!account.enabled,
          ...body,
        });
      else await api('users', 'POST', body);
      form?.reset();
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const options = roles.map((r) => <option key={r}>{r}</option>);
  return (
    <section className="panel access">
      <h2>New account</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void save(
            Object.fromEntries(new FormData(e.currentTarget)),
            undefined,
            e.currentTarget,
          );
        }}
      >
        <label>
          Username
          <input
            name="username"
            required
            pattern="[a-z][a-z0-9_\-]{2,31}"
            autoComplete="off"
          />
        </label>
        <small>
          3–32 characters. Start with a lowercase letter. Use lowercase letters,
          digits, underscores or hyphens.
        </small>
        <label>
          Password
          <input
            name="password"
            type="password"
            minLength={15}
            maxLength={128}
            autoComplete="new-password"
            required
          />
        </label>
        <small>15–128 characters</small>
        <label>
          Role<select name="role">{options}</select>
        </label>
        <button className="primary" disabled={busy}>
          Create account
        </button>
      </form>
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      <h2>Accounts</h2>
      <p className="muted">Changing access signs the affected user out.</p>
      {accounts.map((a) => (
        <div className="account" key={a.username}>
          <b>{a.username}</b>
          {a.username === user.username ? (
            <small>Admin · You</small>
          ) : (
            <>
              <select
                disabled={busy}
                aria-label={'Role for ' + a.username}
                value={a.role}
                onChange={(e) => void save({ role: e.target.value }, a)}
              >
                {options}
              </select>
              <button
                disabled={busy}
                className="secondary"
                onClick={() => void save({ enabled: !a.enabled }, a)}
              >
                {a.enabled ? 'Disable' : 'Enable'}
              </button>
            </>
          )}
        </div>
      ))}
    </section>
  );
}
