import net from 'node:net';
import type { WebSocket } from 'ws';
import { encode, InstructionParser } from './guac-protocol.js';
import { connectionSettings, type Machine } from './machines.js';
import { isReachable, type Endpoint } from './reachability.js';

/** Sent as the WebSocket close reason: Guacamole status codes, and 9001 of our own. */
const STATUS = {
  SERVER_ERROR: '512',
  MACHINE_UNREACHABLE: '9001',
  BAD_INPUT: '768',
} as const;

/** Opcode of messages between the browser library and this server, which guacd never sees. */
const INTERNAL_OPCODE = '';

/** The host mirrors its own screen size, so this is only a starting value. */
const INITIAL_SIZE = [1920, 1080, 96] as const;
const IMAGE_FORMATS = ['image/png', 'image/jpeg', 'image/webp'] as const;

const CLOSE_NORMAL = 1000;
const CLOSE_FAILED = 4000;

/** Joins a browser to a machine through guacd until either side leaves. */
export const openTunnel = async (
  browser: WebSocket,
  machine: Machine,
  guacdEndpoint: Endpoint,
): Promise<void> => {
  // guacd takes far longer to give up on a machine that is off.
  if (!(await isReachable(machine))) {
    browser.close(CLOSE_FAILED, STATUS.MACHINE_UNREACHABLE);
    return;
  }
  if (browser.readyState !== browser.OPEN) return;

  const guacd = net.connect(guacdEndpoint);
  guacd.setEncoding('utf8');
  guacd.setNoDelay(true);

  const fail = (status: string) => {
    if (browser.readyState === browser.OPEN) browser.close(CLOSE_FAILED, status);
    guacd.destroy();
  };

  guacd.on('connect', () => guacd.write(encode('select', machine.protocol)));
  guacd.on('error', (error) => {
    console.error(`guacd connection failed for ${machine.id}: ${error.message}`);
    fail(STATUS.SERVER_ERROR);
  });
  guacd.on('close', () => {
    if (browser.readyState === browser.OPEN) browser.close(CLOSE_NORMAL);
  });
  browser.on('close', () => guacd.end(encode('disconnect')));

  relayToGuacd(browser, guacd, relayToBrowser(guacd, browser, machine, fail), fail);
};

/** Does the handshake, then relays. Returns whether the handshake has ended. */
const relayToBrowser = (
  guacd: net.Socket,
  browser: WebSocket,
  machine: Machine,
  fail: (status: string) => void,
): (() => boolean) => {
  let ready = false;
  const handshake = new InstructionParser();

  const onHandshake = (chunk: string) => {
    try {
      const instructions = handshake.push(chunk);
      for (const [index, [opcode, ...args]] of instructions.entries()) {
        if (opcode === 'args') guacd.write(answerHandshake(machine, args));
        if (opcode === 'ready') {
          const alreadyParsed = instructions.slice(index + 1).map((rest) => encode(...rest));
          ready = true;
          guacd.off('data', onHandshake);
          browser.send(
            encode(INTERNAL_OPCODE, args[0] ?? '') +
              alreadyParsed.join('') +
              handshake.takeRemainder(),
          );
          guacd.on('data', (text: string) => browser.send(text));
          return;
        }
      }
    } catch {
      fail(STATUS.SERVER_ERROR);
    }
  };
  guacd.on('data', onHandshake);
  return () => ready;
};

const answerHandshake = (machine: Machine, [version = '', ...names]: string[]): string => {
  const settings = connectionSettings(machine);
  return [
    encode('size', ...INITIAL_SIZE),
    encode('audio'),
    encode('video'),
    encode('image', ...IMAGE_FORMATS),
    encode('connect', version, ...names.map((name) => settings[name] ?? '')),
  ].join('');
};

const relayToGuacd = (
  browser: WebSocket,
  guacd: net.Socket,
  isReady: () => boolean,
  fail: (status: string) => void,
): void => {
  const parser = new InstructionParser();
  browser.on('message', (data) => {
    try {
      for (const instruction of parser.push(String(data))) {
        if (instruction[0] === INTERNAL_OPCODE) browser.send(encode(...instruction));
        // Before that, the browser could answer guacd's questions itself and pick any host.
        else if (isReady() && guacd.writable) guacd.write(encode(...instruction));
      }
    } catch {
      fail(STATUS.BAD_INPUT);
    }
  });
};
