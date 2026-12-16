import { useState } from 'react';
import { Eye, EyeOff, Loader2, X } from 'lucide-react';
import { signIn, signUp } from '../lib/auth.ts';

interface AuthModalProps {
  open: boolean;
  onClose: () => void;
  onSignedIn: () => void | Promise<void>;
}

export function AuthModal({ open, onClose, onSignedIn }: AuthModalProps) {
  const [mode, setMode] = useState<'login' | 'signup'>('login');
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  if (!open) return null;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      if (mode === 'login') await signIn(email, password);
      else await signUp(displayName, email, password);
      setPassword('');
      await onSignedIn();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  const switchMode = () => {
    setMode(mode === 'login' ? 'signup' : 'login');
    setError('');
  };

  const field =
    'w-full px-3 py-2.5 text-sm rounded-md border border-neutral-300 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900 outline-none focus:border-neutral-500';

  return (
    <div className="fixed inset-0 z-[80] bg-black/60 flex items-center justify-center p-4" role="dialog" aria-modal="true">
      <div className="relative w-full max-w-sm space-y-3">
        <div className="bg-white dark:bg-black border border-neutral-200 dark:border-neutral-800 rounded-xl px-8 pt-10 pb-6">
          <button
            type="button"
            onClick={onClose}
            className="absolute top-3 right-3 text-neutral-500 hover:text-neutral-900 dark:hover:text-white"
            aria-label="Close"
          >
            <X className="w-5 h-5" />
          </button>
          <h1 className="font-editorial text-4xl text-center mb-2">FashionVerse</h1>
          {mode === 'signup' && (
            <p className="text-center text-sm font-semibold text-neutral-500 mb-4">
              Sign up to share looks, stories and chat with creators.
            </p>
          )}
          <form onSubmit={submit} className="space-y-2 mt-6">
            {mode === 'signup' && (
              <input
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="Full name"
                autoComplete="name"
                maxLength={80}
                required
                className={field}
              />
            )}
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Email"
              autoComplete="email"
              required
              autoFocus
              className={field}
            />
            <div className="relative">
              <input
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Password"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                minLength={mode === 'signup' ? 8 : undefined}
                required
                className={`${field} pr-10`}
              />
              <button
                type="button"
                onClick={() => setShowPassword(!showPassword)}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-neutral-500"
                aria-label={showPassword ? 'Hide password' : 'Show password'}
              >
                {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
            {mode === 'signup' && <p className="text-[11px] text-neutral-500">At least 8 characters.</p>}
            <button
              type="submit"
              disabled={busy}
              className="w-full mt-2 py-2 rounded-lg bg-violet-600 hover:bg-violet-700 disabled:opacity-60 text-white text-sm font-semibold inline-flex items-center justify-center gap-2"
            >
              {busy && <Loader2 className="w-4 h-4 animate-spin" />}
              {mode === 'login' ? 'Log in' : 'Sign up'}
            </button>
            {error && (
              <p className="text-sm text-center text-red-600 pt-2" role="alert">
                {error}
              </p>
            )}
          </form>
        </div>
        <div className="bg-white dark:bg-black border border-neutral-200 dark:border-neutral-800 rounded-xl py-5 text-center text-sm">
          {mode === 'login' ? "Don't have an account? " : 'Have an account? '}
          <button type="button" onClick={switchMode} className="font-semibold text-violet-600">
            {mode === 'login' ? 'Sign up' : 'Log in'}
          </button>
        </div>
      </div>
    </div>
  );
}
