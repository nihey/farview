import { describe, expect, it } from 'vitest';
import { describeFailure } from './failure';

describe('describeFailure', () => {
  it('says what happened and what to do for each known cause', () => {
    expect(describeFailure(519, 'Mac')).toBe(
      'Mac is not answering. Check that it is on, awake and connected to the network.',
    );
    expect(describeFailure(769, 'Mac')).toMatch(/refused the saved user name or password/);
    expect(describeFailure(520, 'Mac')).toMatch(/log in at Mac/i);
  });

  it('includes the code when the cause is unknown', () => {
    expect(describeFailure(515, 'Mac')).toMatch(/515/);
  });

  it('reports an ordinary end of the session without blaming anything', () => {
    expect(describeFailure(0, 'Mac')).toBe('The connection to Mac has ended.');
  });
});
