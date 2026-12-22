import Guacamole from 'guacamole-common-js';

const { Code } = Guacamole.Status;

/** The browser lost farview itself, as opposed to farview losing the computer. */
export const LOST_SERVER = -1;

/** The farview server found the computer off or out of reach; see `tunnel.ts`. */
export const MACHINE_UNREACHABLE = 9001;

/**
 * Code for a tunnel that failed. The farview server closes with a numeric reason; without
 * one, the library reports the same codes as if the computer were missing.
 */
export const tunnelFailure = ({ code, message }: { code: number; message?: string }): number =>
  message !== undefined && /^\d+$/.test(message) ? code : LOST_SERVER;

/** What to tell the user when a screen connection ends, from its Guacamole status code. */
export const describeFailure = (code: number, machine: string): string => {
  switch (code) {
    case Code.SUCCESS:
      return `The connection to ${machine} has ended.`;
    case LOST_SERVER:
      return 'Lost the connection to farview. Check the network of this device, then connect again.';
    case MACHINE_UNREACHABLE:
    case Code.UPSTREAM_TIMEOUT:
      return `${machine} is not answering. Check that it is on, awake and connected to the network.`;
    // farview reached the computer just before, so guacd means that logging in failed.
    case Code.UPSTREAM_NOT_FOUND:
    case Code.CLIENT_UNAUTHORIZED:
    case Code.CLIENT_FORBIDDEN:
      return `${machine} did not accept the connection. Check its user name and password in machines.json, then restart farview.`;
    case Code.UPSTREAM_UNAVAILABLE:
    case Code.SESSION_CONFLICT:
    case Code.SESSION_CLOSED:
      return `${machine} is not sharing a screen. If it restarted or is locked, log in at ${machine} first.`;
    default:
      return `The connection to ${machine} failed (code ${code}). The farview server log has the details.`;
  }
};
