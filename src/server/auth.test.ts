import { describe, expect, it } from 'vitest';
import { Auth } from './auth.js';

const HOUR = 60 * 60 * 1000;
const PASSWORD = 'correct horse battery';

describe('Auth', () => {
  it('refuses to start with a short password', () => {
    expect(() => new Auth('short')).toThrow(/12/);
  });

  it('opens a session only for the right password', () => {
    const auth = new Auth(PASSWORD);
    expect(auth.login('wrong')).toBeNull();
    const token = auth.login(PASSWORD);
    expect(auth.check(token!)).toBe(true);
    expect(auth.check('made-up')).toBe(false);
    expect(auth.check(undefined)).toBe(false);
  });

  it('ends a session on logout and after 12 hours', () => {
    let now = 0;
    const auth = new Auth(PASSWORD, () => now);
    const first = auth.login(PASSWORD)!;
    auth.logout(first);
    expect(auth.check(first)).toBe(false);

    const second = auth.login(PASSWORD)!;
    now = 12 * HOUR - 1;
    expect(auth.check(second)).toBe(true);
    now = 12 * HOUR;
    expect(auth.check(second)).toBe(false);
  });

  it('locks after 5 failures, even for the right password, until a minute passes', () => {
    let now = 0;
    const auth = new Auth(PASSWORD, () => now);
    for (let i = 0; i < 5; i++) expect(auth.login('wrong')).toBeNull();
    expect(auth.login(PASSWORD)).toBe('locked');
    now = 60_000;
    expect(auth.login(PASSWORD)).toMatch(/^[\w-]{40,}$/);
  });
});
