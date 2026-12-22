import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { KeyPacer } from './key-pacer';

const GAP = 10;
let sent: string[];
let pacer: KeyPacer;

beforeEach(() => {
  vi.useFakeTimers();
  sent = [];
  pacer = new KeyPacer((pressed, keysym) => sent.push(`${pressed ? '+' : '-'}${keysym}`), GAP);
});
afterEach(() => vi.useRealTimers());

describe('KeyPacer', () => {
  it('sends a key at once when nothing was sent just before', () => {
    pacer.send(true, 1);
    expect(sent).toEqual(['+1']);
    vi.advanceTimersByTime(GAP);
    pacer.send(false, 1);
    expect(sent).toEqual(['+1', '-1']);
  });

  it('spreads out the key presses of a burst without reordering them', () => {
    for (const keysym of [1, 2, 3]) {
      pacer.send(true, keysym);
      pacer.send(false, keysym);
    }
    expect(sent).toEqual(['+1', '-1']);
    vi.advanceTimersByTime(GAP);
    expect(sent).toEqual(['+1', '-1', '+2', '-2']);
    vi.advanceTimersByTime(GAP);
    expect(sent).toEqual(['+1', '-1', '+2', '-2', '+3', '-3']);
  });

  it('never holds back a release, which would make the key repeat', () => {
    pacer.send(true, 1);
    pacer.send(false, 1);
    expect(sent).toEqual(['+1', '-1']);
  });

  it('sends what is left on flush, so no key stays pressed', () => {
    for (const keysym of [1, 2]) {
      pacer.send(true, keysym);
      pacer.send(false, keysym);
    }
    pacer.flush();
    expect(sent).toEqual(['+1', '-1', '+2', '-2']);
    vi.advanceTimersByTime(10 * GAP);
    expect(sent).toEqual(['+1', '-1', '+2', '-2']);
  });
});
