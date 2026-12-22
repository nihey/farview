const KEY = {
  tab: 0xff09,
  escape: 0xff1b,
  delete: 0xffff,
  space: 0x20,
  q: 0x71,
  control: 0xffe3,
  alt: 0xffe9,
  super: 0xffeb,
} as const;

interface Shortcut {
  label: string;
  keysyms: readonly number[];
}

/** Key combinations the browser or this device would otherwise keep for itself. */
export const SHORTCUTS: Record<'rdp' | 'vnc', Shortcut[]> = {
  rdp: [
    { label: 'Super (Activities)', keysyms: [KEY.super] },
    { label: 'Alt + Tab', keysyms: [KEY.alt, KEY.tab] },
    { label: 'Ctrl + Alt + Delete', keysyms: [KEY.control, KEY.alt, KEY.delete] },
    { label: 'Escape', keysyms: [KEY.escape] },
    { label: 'Tab', keysyms: [KEY.tab] },
  ],
  vnc: [
    { label: 'Cmd + Space (Spotlight)', keysyms: [KEY.super, KEY.space] },
    { label: 'Cmd + Tab', keysyms: [KEY.super, KEY.tab] },
    { label: 'Cmd + Q', keysyms: [KEY.super, KEY.q] },
    { label: 'Escape', keysyms: [KEY.escape] },
    { label: 'Tab', keysyms: [KEY.tab] },
  ],
};
