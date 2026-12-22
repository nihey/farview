import { createHash, randomBytes, timingSafeEqual } from 'node:crypto';

const MIN_PASSWORD_LENGTH = 12;
const MAX_FAILURES = 5;
const LOCK_WINDOW_MS = 60_000;
export const SESSION_LIFETIME_MS = 12 * 60 * 60 * 1000;

const digest = (value: string): Buffer => createHash('sha256').update(value).digest();

/** One shared password and in-memory sessions; restarting the server signs everyone out. */
export class Auth {
  private readonly password: Buffer;
  private readonly sessions = new Map<string, number>();
  private failures: number[] = [];

  constructor(
    password: string,
    private readonly now: () => number = Date.now,
  ) {
    if (password.length < MIN_PASSWORD_LENGTH) {
      throw new Error(`The password must have at least ${MIN_PASSWORD_LENGTH} characters`);
    }
    this.password = digest(password);
  }

  /** Returns a session token, null for a wrong password, or 'locked' after repeated failures. */
  login(attempt: string): string | null | 'locked' {
    const now = this.now();
    this.failures = this.failures.filter((at) => now - at < LOCK_WINDOW_MS);
    if (this.failures.length >= MAX_FAILURES) return 'locked';

    if (!timingSafeEqual(digest(attempt), this.password)) {
      this.failures.push(now);
      return null;
    }

    this.failures = [];
    this.dropExpired(now);
    const token = randomBytes(32).toString('base64url');
    this.sessions.set(token, now + SESSION_LIFETIME_MS);
    return token;
  }

  check(token: string | undefined): boolean {
    const expiresAt = token === undefined ? undefined : this.sessions.get(token);
    return expiresAt !== undefined && this.now() < expiresAt;
  }

  logout(token: string | undefined): void {
    if (token !== undefined) this.sessions.delete(token);
  }

  private dropExpired(now: number): void {
    for (const [token, expiresAt] of this.sessions) {
      if (now >= expiresAt) this.sessions.delete(token);
    }
  }
}
