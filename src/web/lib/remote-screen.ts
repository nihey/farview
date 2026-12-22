import Guacamole from 'guacamole-common-js';
import { tunnelFailure } from './failure';
import { KeyPacer } from './key-pacer';
import { attachKeyboard } from './keyboard';
import { fitScale, placeAxis } from './screen-geometry';

export type TouchMode = 'trackpad' | 'direct';

interface RemoteScreenEvents {
  /** The first picture has arrived, which takes a few seconds after connecting. */
  onShown: () => void;
  /** Called once, with a Guacamole status code; 0 means an ordinary end. */
  onEnded: (code: number) => void;
}

/** A computer that accepts the connection but shares no screen never sends a picture. */
const FIRST_PICTURE_TIMEOUT_MS = 15_000;
const MOUSE_EVENTS = ['mousedown', 'mousemove', 'mouseup'];
const TEXT = 'text/plain';
/** GNOME misplaced 1 accent in 18 phrases at 4 ms and none at 10 ms. */
const KEY_GAP_MS = 20;

/** A live connection to one machine, drawn and controlled inside a stage element. */
export class RemoteScreen {
  private readonly client: Guacamole.Client;
  private readonly display: Guacamole.Display;
  private readonly element: HTMLElement;
  private readonly keys = new KeyPacer(
    (pressed, keysym) => this.client.sendKeyEvent(pressed ? 1 : 0, keysym),
    KEY_GAP_MS,
  );
  private readonly cleanups: (() => void)[] = [];
  private readonly touchHandlers: Record<
    TouchMode,
    Guacamole.Mouse.Touchpad | Guacamole.Mouse.Touchscreen
  >;
  private touch: Guacamole.Mouse.Touchpad | Guacamole.Mouse.Touchscreen;
  private zoom = 1;
  private offset = { x: 0, y: 0 };
  private pointer = { x: 0, y: 0 };
  private clipboard = '';
  private shown = false;
  private ended = false;

  constructor(
    private readonly stage: HTMLElement,
    machineId: string,
    private readonly events: RemoteScreenEvents,
  ) {
    const tunnel = new Guacamole.WebSocketTunnel(`/api/connect/${machineId}`);
    this.client = new Guacamole.Client(tunnel);
    this.display = this.client.getDisplay();
    this.element = this.display.getElement();
    this.element.style.position = 'absolute';
    stage.prepend(this.element);

    tunnel.onerror = (status) => this.end(tunnelFailure(status));
    this.client.onerror = ({ code }) => this.end(code);
    tunnel.onstatechange = (state) => {
      if (state === Guacamole.Tunnel.State.CLOSED) this.end(Guacamole.Status.Code.SUCCESS);
    };
    this.touchHandlers = {
      trackpad: new Guacamole.Mouse.Touchpad(this.trackpadSurface()),
      direct: new Guacamole.Mouse.Touchscreen(this.element),
    };
    this.touch = this.touchHandlers.trackpad;

    this.waitForPicture();
    this.keepFitted();
    this.shareClipboard();
    this.cleanups.push(attachKeyboard(stage, (pressed, keysym) => this.keys.send(pressed, keysym)));
    this.listenToMouse();
    this.setTouchMode('trackpad');
    this.client.connect('');
  }

  disconnect(): void {
    this.ended = true;
    this.release();
    this.client.disconnect();
    this.element.remove();
  }

  /** 1 shows the whole screen; larger values zoom in and follow the pointer. */
  setZoom(zoom: number): void {
    this.zoom = zoom;
    this.layout();
  }

  setTouchMode(mode: TouchMode): void {
    this.touch.offEach(MOUSE_EVENTS, this.onTouch);
    this.touch = this.touchHandlers[mode];
    // Each handler remembers its own position; continue from where the pointer is.
    this.moveTouchPointer(this.pointer);
    this.touch.onEach(MOUSE_EVENTS, this.onTouch);
  }

  /** Presses the keys in order and releases them in reverse. */
  pressKeys(keysyms: readonly number[]): void {
    for (const keysym of keysyms) this.keys.send(true, keysym);
    for (const keysym of keysyms.toReversed()) this.keys.send(false, keysym);
  }

  /** Copies this device's clipboard to the machine, if the browser allows reading it. */
  async pushClipboard({ onlyIfChanged = false } = {}): Promise<void> {
    const text = await navigator.clipboard.readText();
    // Before the first picture the machine would not receive it.
    if (!text || !this.shown || (onlyIfChanged && text === this.clipboard)) return;
    this.clipboard = text;
    const writer = new Guacamole.StringWriter(this.client.createClipboardStream(TEXT));
    writer.sendText(text);
    writer.sendEnd();
  }

  private release(): void {
    for (const cleanup of this.cleanups.splice(0)) cleanup();
    this.keys.flush();
  }

  private moveTouchPointer({ x, y }: { x: number; y: number }): void {
    Object.assign(this.touch.currentState, { x, y });
  }

  private end(code: number): void {
    if (this.ended) return;
    this.ended = true;
    // Give the keyboard back to the page, for the button that connects again.
    this.release();
    this.events.onEnded(code);
  }

  private waitForPicture(): void {
    const timer = setTimeout(() => {
      this.end(Guacamole.Status.Code.SESSION_CLOSED);
      this.client.disconnect();
    }, FIRST_PICTURE_TIMEOUT_MS);
    this.cleanups.push(() => clearTimeout(timer));
    this.display.onresize = (width) => {
      this.layout();
      if (!width || this.ended) return;
      clearTimeout(timer);
      this.shown = true;
      this.events.onShown();
    };
  }

  private keepFitted(): void {
    const observer = new ResizeObserver(() => this.layout());
    observer.observe(this.stage);
    this.cleanups.push(() => observer.disconnect());
  }

  private layout(): void {
    const screen = { width: this.display.getWidth(), height: this.display.getHeight() };
    const view = { width: this.stage.clientWidth, height: this.stage.clientHeight };
    const scale = fitScale(screen, view) * this.zoom;
    if (scale !== this.display.getScale()) {
      const change = scale / this.display.getScale();
      this.pointer = { x: this.pointer.x * change, y: this.pointer.y * change };
      this.moveTouchPointer(this.pointer);
      this.display.scale(scale);
    }
    this.offset = {
      x: placeAxis({
        content: screen.width * scale,
        view: view.width,
        pointer: this.pointer.x,
        offset: this.offset.x,
      }),
      y: placeAxis({
        content: screen.height * scale,
        view: view.height,
        pointer: this.pointer.y,
        offset: this.offset.y,
      }),
    };
    this.element.style.left = `${this.offset.x}px`;
    this.element.style.top = `${this.offset.y}px`;
  }

  /**
   * Touches anywhere on the stage, measured against the picture. On an upright phone the
   * picture is a thin strip, too small to be the trackpad itself.
   */
  private trackpadSurface(): HTMLElement {
    const { stage, element } = this;
    const surface: Pick<HTMLElement, 'addEventListener' | 'offsetWidth' | 'offsetHeight'> = {
      addEventListener: stage.addEventListener.bind(stage),
      get offsetWidth() {
        return element.offsetWidth;
      },
      get offsetHeight() {
        return element.offsetHeight;
      },
    };
    return surface as HTMLElement;
  }

  private listenToMouse(): void {
    const mouse = new Guacamole.Mouse(this.element);
    let drawnByBrowser = false;
    this.display.oncursor = (canvas, x, y) => {
      drawnByBrowser = mouse.setCursor(canvas, x, y);
    };
    mouse.onEach(MOUSE_EVENTS, (event) => {
      this.display.showCursor(!drawnByBrowser);
      this.sendPointer(event);
    });
  }

  private readonly onTouch = (event: Guacamole.Event): void => {
    this.display.showCursor(true);
    this.sendPointer(event);
  };

  private sendPointer(event: Guacamole.Event): void {
    const { state } = event as Guacamole.Mouse.Event;
    this.client.sendMouseState(state, true);
    this.pointer = { x: state.x, y: state.y };
    this.layout();
  }

  private shareClipboard(): void {
    this.client.onclipboard = (stream, mimetype) => {
      if (!mimetype.startsWith(TEXT)) return;
      const reader = new Guacamole.StringReader(stream);
      let text = '';
      reader.ontext = (part) => (text += part);
      reader.onend = () => {
        this.clipboard = text;
        // Refused while the page is in the background; the next copy tries again.
        navigator.clipboard.writeText(text).catch(() => {});
      };
    };

    // Firefox and Safari only allow this from a click, which the toolbar button covers.
    const onFocus = () => void this.pushClipboard({ onlyIfChanged: true }).catch(() => {});
    window.addEventListener('focus', onFocus);
    this.cleanups.push(() => window.removeEventListener('focus', onFocus));
  }
}
