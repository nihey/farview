// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { attachKeyboard } from './keyboard';

const SHIFT = 0xffe1;
const LOWER_A = 0x61;
const F5 = 0xffc2;

let element: HTMLElement;
let sent: [pressed: boolean, keysym: number][];
let detach: () => void;

const press = (
  type: 'keydown' | 'keypress' | 'keyup',
  init: KeyboardEventInit & { keyCode: number },
) => element.dispatchEvent(new KeyboardEvent(type, { bubbles: true, cancelable: true, ...init }));

beforeEach(() => {
  element = document.body.appendChild(document.createElement('div'));
  sent = [];
  detach = attachKeyboard(element, (pressed, keysym) => sent.push([pressed, keysym]));
});

afterEach(() => {
  detach();
  element.remove();
});

describe('attachKeyboard', () => {
  it('sends a typed letter once', () => {
    press('keydown', { key: 'a', code: 'KeyA', keyCode: 65 });
    press('keypress', { key: 'a', code: 'KeyA', keyCode: LOWER_A, charCode: LOWER_A });
    press('keyup', { key: 'a', code: 'KeyA', keyCode: 65 });
    expect(sent).toEqual([
      [true, LOWER_A],
      [false, LOWER_A],
    ]);
  });

  it('keeps browser shortcuts such as F5 from acting on this page', () => {
    expect(press('keydown', { key: 'F5', code: 'F5', keyCode: 116 })).toBe(false);
    expect(sent).toEqual([[true, F5]]);
  });

  it.each(['window', 'element'])('releases a held key when the %s loses focus', (target) => {
    press('keydown', { key: 'Shift', code: 'ShiftLeft', keyCode: 16, shiftKey: true });
    expect(sent).toEqual([[true, SHIFT]]);
    (target === 'window' ? window : element).dispatchEvent(new FocusEvent('blur'));
    expect(sent).toEqual([
      [true, SHIFT],
      [false, SHIFT],
    ]);
  });

  it('stops listening once detached', () => {
    detach();
    press('keydown', { key: 'a', code: 'KeyA', keyCode: 65 });
    expect(sent).toEqual([]);
  });
});
