import { describe, expect, it } from 'vitest';
import { fitScale, placeAxis } from './screen-geometry';

describe('fitScale', () => {
  it('fits the whole screen inside the window, whichever side is tighter', () => {
    expect(fitScale({ width: 1920, height: 1080 }, { width: 960, height: 1000 })).toBe(0.5);
    expect(fitScale({ width: 1920, height: 1080 }, { width: 5000, height: 540 })).toBe(0.5);
  });

  it('stays usable before either size is known', () => {
    expect(fitScale({ width: 0, height: 0 }, { width: 960, height: 540 })).toBe(1);
    expect(fitScale({ width: 1920, height: 1080 }, { width: 0, height: 0 })).toBe(1);
  });
});

describe('placeAxis', () => {
  const zoomedIn = { content: 1000, view: 400 };

  it('centres a screen smaller than the window', () => {
    expect(placeAxis({ content: 300, view: 400, pointer: 10, offset: -50 })).toBe(50);
  });

  it('does not move while the pointer is comfortably in view', () => {
    expect(placeAxis({ ...zoomedIn, pointer: 300, offset: -100 })).toBe(-100);
  });

  it('follows the pointer when it nears an edge', () => {
    // A fifth of the window (80) stays visible beyond the pointer.
    expect(placeAxis({ ...zoomedIn, pointer: 600, offset: -100 })).toBe(-280);
    expect(placeAxis({ ...zoomedIn, pointer: 150, offset: -100 })).toBe(-70);
  });

  it('never shows space beyond the edge of the screen', () => {
    expect(placeAxis({ ...zoomedIn, pointer: 0, offset: -100 })).toBe(0);
    expect(placeAxis({ ...zoomedIn, pointer: 1000, offset: -100 })).toBe(-600);
  });
});
