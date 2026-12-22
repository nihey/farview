import Guacamole from 'guacamole-common-js';

/**
 * Sends the keys typed inside an element. Held keys are released when focus moves
 * away; otherwise switching windows with Alt+Tab would leave Alt pressed remotely.
 */
export const attachKeyboard = (
  element: HTMLElement,
  send: (pressed: boolean, keysym: number) => void,
): (() => void) => {
  const keyboard = new Guacamole.Keyboard(element);
  keyboard.onkeydown = (keysym) => {
    send(true, keysym);
    return false;
  };
  keyboard.onkeyup = (keysym) => send(false, keysym);

  const release = () => keyboard.reset();
  window.addEventListener('blur', release);
  element.addEventListener('blur', release, true);

  return () => {
    release();
    keyboard.onkeydown = null;
    keyboard.onkeyup = null;
    window.removeEventListener('blur', release);
    element.removeEventListener('blur', release, true);
  };
};
