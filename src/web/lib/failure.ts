import Guacamole from 'guacamole-common-js';

const { Code } = Guacamole.Status;

/** What to tell the user when a screen connection ends, from its Guacamole status code. */
export const describeFailure = (code: number, machine: string): string => {
  switch (code) {
    case Code.SUCCESS:
      return `The connection to ${machine} has ended.`;
    case Code.UPSTREAM_NOT_FOUND:
    case Code.UPSTREAM_TIMEOUT:
      return `${machine} is not answering. Check that it is on, awake and connected to the network.`;
    case Code.CLIENT_UNAUTHORIZED:
    case Code.CLIENT_FORBIDDEN:
      return `${machine} refused the saved user name or password. Correct them in machines.json and restart farview.`;
    case Code.UPSTREAM_UNAVAILABLE:
    case Code.SESSION_CONFLICT:
    case Code.SESSION_CLOSED:
      return `${machine} is not sharing a screen. If it restarted or is locked, log in at ${machine} first.`;
    default:
      return `The connection to ${machine} failed (code ${code}). The farview server log has the details.`;
  }
};
