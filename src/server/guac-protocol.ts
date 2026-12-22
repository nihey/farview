/**
 * The Guacamole protocol: instructions such as `4.size,4.1920,4.1080;`, where each
 * element is prefixed with its length in Unicode code points.
 */

const MAX_ELEMENT_LENGTH = 1_000_000;
const MAX_LENGTH_DIGITS = String(MAX_ELEMENT_LENGTH).length;

export const encode = (...elements: (string | number)[]): string =>
  elements
    .map(String)
    .map((element) => `${[...element].length}.${element}`)
    .join(',') + ';';

/** Splits a stream of text into instructions, keeping incomplete input for the next call. */
export class InstructionParser {
  private buffer = '';

  push(chunk: string): string[][] {
    this.buffer += chunk;
    const instructions: string[][] = [];
    for (let next = this.read(); next; next = this.read()) instructions.push(next);
    return instructions;
  }

  /** Hands over the input not parsed yet, for when the caller stops parsing. */
  takeRemainder(): string {
    const remainder = this.buffer;
    this.buffer = '';
    return remainder;
  }

  /** Reads one whole instruction from the buffer, or returns null if more input is needed. */
  private read(): string[] | null {
    const elements: string[] = [];
    let position = 0;

    for (;;) {
      const length = this.readLength(position);
      if (length === null) return null;

      const start = this.buffer.indexOf('.', position) + 1;
      const end = this.skipCodePoints(start, length);
      if (end >= this.buffer.length) return null;

      elements.push(this.buffer.slice(start, end));
      const terminator = this.buffer[end];
      position = end + 1;

      if (terminator === ';') {
        this.buffer = this.buffer.slice(position);
        return elements;
      }
      if (terminator !== ',') throw new Error('Malformed Guacamole instruction');
    }
  }

  private readLength(position: number): number | null {
    const dot = this.buffer.indexOf('.', position);
    const digits = this.buffer.slice(position, dot === -1 ? undefined : dot);
    if (!/^\d*$/.test(digits) || (dot !== -1 && digits === '')) {
      throw new Error('Malformed Guacamole instruction');
    }
    if (digits.length > MAX_LENGTH_DIGITS || Number(digits) > MAX_ELEMENT_LENGTH) {
      throw new Error('Guacamole instruction element is too long');
    }
    return dot === -1 ? null : Number(digits);
  }

  private skipCodePoints(start: number, count: number): number {
    let position = start;
    for (let i = 0; i < count && position < this.buffer.length; i++) {
      position += this.buffer.codePointAt(position)! > 0xffff ? 2 : 1;
    }
    return position;
  }
}
