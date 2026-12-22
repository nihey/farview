import { describe, expect, it } from 'vitest';
import { describeFailure, LOST_SERVER, MACHINE_UNREACHABLE, tunnelFailure } from './failure';

describe('describeFailure', () => {
  it('says what happened and what to do for each known cause', () => {
    expect(describeFailure(MACHINE_UNREACHABLE, 'Mac')).toBe(
      'Mac is not answering. Check that it is on, awake and connected to the network.',
    );
    // guacd reports a wrong VNC password as 519, "not found".
    expect(describeFailure(519, 'Mac')).toMatch(/user name and password/);
    expect(describeFailure(769, 'Mac')).toMatch(/user name and password/);
    expect(describeFailure(520, 'Mac')).toMatch(/log in at Mac/i);
  });

  it('does not blame the computer when farview itself is out of reach', () => {
    expect(describeFailure(LOST_SERVER, 'Mac')).toBe(
      'Lost the connection to farview. Check the network of this device, then connect again.',
    );
  });

  it('includes the code when the cause is unknown', () => {
    expect(describeFailure(515, 'Mac')).toMatch(/515/);
  });

  it('reports an ordinary end of the session without blaming anything', () => {
    expect(describeFailure(0, 'Mac')).toBe('The connection to Mac has ended.');
  });
});

describe('tunnelFailure', () => {
  it('keeps a code the farview server gave as the reason', () => {
    expect(tunnelFailure({ code: 9001, message: '9001' })).toBe(MACHINE_UNREACHABLE);
  });

  it('recognises a connection that broke without a reason, or went silent', () => {
    expect(tunnelFailure({ code: 519 })).toBe(LOST_SERVER);
    expect(tunnelFailure({ code: 514, message: 'Server timeout.' })).toBe(LOST_SERVER);
  });
});
