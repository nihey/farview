import { describe, expect, it } from 'vitest';
import { encode, InstructionParser } from './guac-protocol.js';

describe('encode', () => {
  it('prefixes each element with its length', () => {
    expect(encode('size', 1920, 1080)).toBe('4.size,4.1920,4.1080;');
  });

  it('counts Unicode code points, not UTF-16 units', () => {
    expect(encode('ção🖥')).toBe('4.ção🖥;');
  });
});

describe('InstructionParser', () => {
  const instruction = ['clipboard', 'a;b,c.d', 'ção 🖥 fim', ''];

  it('reads back what encode writes', () => {
    expect(new InstructionParser().push(encode(...instruction))).toEqual([instruction]);
  });

  it('reassembles an instruction split at any position', () => {
    const raw = encode(...instruction);
    for (let i = 0; i <= raw.length; i++) {
      const parser = new InstructionParser();
      const parsed = [...parser.push(raw.slice(0, i)), ...parser.push(raw.slice(i))];
      expect(parsed, `split at ${i}`).toEqual([instruction]);
    }
  });

  it('returns several instructions from one chunk', () => {
    const parser = new InstructionParser();
    expect(parser.push(encode('sync', 1) + encode('nop') + '4.sy')).toEqual([
      ['sync', '1'],
      ['nop'],
    ]);
    expect(parser.push('nc,1.2;')).toEqual([['sync', '2']]);
  });

  it('rejects malformed input instead of buffering it forever', () => {
    expect(() => new InstructionParser().push('GET / HTTP/1.1\r\n')).toThrow(/malformed/i);
    expect(() => new InstructionParser().push('3.abcX')).toThrow(/malformed/i);
    expect(() => new InstructionParser().push('99999999.a')).toThrow(/too long/i);
  });
});
