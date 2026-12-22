import { useState, type FormEvent } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { login, type LoginResult } from '@/lib/api';

const PROBLEMS: Record<Exclude<LoginResult, 'ok'>, string> = {
  wrong: 'That password is not right.',
  locked: 'Too many attempts. Wait a minute, then try again.',
};

export const LoginForm = ({ onSignedIn }: { onSignedIn: () => Promise<void> }) => {
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const password = String(new FormData(event.currentTarget).get('password'));
    setBusy(true);
    setProblem('');
    try {
      const result = await login(password);
      if (result === 'ok') await onSignedIn();
      else setProblem(PROBLEMS[result]);
    } catch {
      setProblem('The farview server is not answering.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-dvh max-w-xs flex-col justify-center px-6">
      <h1 className="text-3xl font-semibold tracking-tight">farview</h1>
      <form onSubmit={submit} className="mt-8 grid gap-2">
        <label htmlFor="password" className="font-medium">
          Password
        </label>
        <Input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          autoFocus
          required
          aria-describedby="problem"
          className="h-11 bg-white text-base"
        />
        <Button type="submit" disabled={busy} className="mt-2 h-11 text-base">
          Sign in
        </Button>
        <p id="problem" role="alert" className="min-h-6 text-destructive">
          {problem}
        </p>
      </form>
    </main>
  );
};
