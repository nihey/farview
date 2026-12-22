type SendKey = (pressed: boolean, keysym: number) => void;

/**
 * Keeps a minimum gap between key presses. When a phone inserts a whole swiped or suggested
 * word, its keys arrive in one burst and GNOME puts accented letters in the wrong place.
 * Normal typing is never delayed, and neither is a release: a key held too long repeats.
 */
export class KeyPacer {
  private readonly waiting: [pressed: boolean, keysym: number][] = [];
  private timer?: ReturnType<typeof setTimeout>;

  constructor(
    private readonly sendNow: SendKey,
    private readonly gapMs: number,
  ) {}

  send(pressed: boolean, keysym: number): void {
    this.waiting.push([pressed, keysym]);
    this.sendDue();
  }

  /** Sends everything that is still waiting, without gaps. */
  flush(): void {
    clearTimeout(this.timer);
    this.timer = undefined;
    for (const [pressed, keysym] of this.waiting.splice(0)) this.sendNow(pressed, keysym);
  }

  private sendDue(): void {
    for (let next = this.waiting[0]; next; next = this.waiting[0]) {
      const [pressed, keysym] = next;
      if (pressed && this.timer !== undefined) return;
      this.waiting.shift();
      this.sendNow(pressed, keysym);
      if (pressed) {
        this.timer = setTimeout(() => {
          this.timer = undefined;
          this.sendDue();
        }, this.gapMs);
      }
    }
  }
}
