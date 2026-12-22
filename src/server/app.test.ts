import { mkdtempSync, writeFileSync } from 'node:fs';
import { once } from 'node:events';
import net, { type AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { WebSocket } from 'ws';
import { createApp } from './app.js';
import { Auth } from './auth.js';
import { encode, InstructionParser } from './guac-protocol.js';
import type { Machine } from './machines.js';

const PASSWORD = 'correct horse battery';
/** Only for tests about it: on a busy machine, a healthy browser can miss it. */
const FAST_HEARTBEAT_MS = 50;
const cleanups: (() => void)[] = [];

const listen = async (server: net.Server): Promise<number> => {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  cleanups.push(() => server.close());
  return (server.address() as AddressInfo).port;
};

/** Stands in for guacd: records what it receives and completes the handshake. */
class FakeGuacd {
  received: string[][] = [];
  socket?: net.Socket;
  closed = false;
  answerDelayMs = 0;
  /** Sent in the same packet as the end of the handshake. */
  afterReady = '';
  readonly server = net.createServer((socket) => {
    this.socket = socket;
    const parser = new InstructionParser();
    socket.setEncoding('utf8');
    socket.on('error', () => {});
    socket.on('close', () => (this.closed = true));
    socket.on('data', (chunk: string) => {
      for (const instruction of parser.push(chunk)) {
        this.received.push(instruction);
        if (instruction[0] === 'select') {
          const args = encode('args', 'VERSION_1_5_0', 'password', 'hostname', 'unknown-option');
          setTimeout(() => socket.write(args), this.answerDelayMs);
        }
        if (instruction[0] === 'connect') {
          socket.write(encode('ready', '$connection') + this.afterReady);
        }
      }
    });
  });
  find = (opcode: string) => this.received.find(([name]) => name === opcode);
}

const until = async <T>(read: () => T | undefined | false): Promise<T> => {
  for (let i = 0; i < 300; i++) {
    const value = read();
    if (value) return value;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error('Timed out waiting');
};

let guacd: FakeGuacd;
let base: string;
let cookie: string;

const start = async (heartbeatMs?: number) => {
  guacd = new FakeGuacd();
  const guacdPort = await listen(guacd.server);
  const hostPort = await listen(net.createServer((socket) => socket.on('error', () => {})));

  const closedServer = net.createServer();
  const closedPort = await listen(closedServer);
  closedServer.close();

  const machine = (id: string, port: number): Machine => ({
    id,
    name: id.toUpperCase(),
    protocol: 'rdp',
    host: '127.0.0.1',
    port,
    username: 'user',
    password: 'machine-secret',
    keyboardLayout: 'en-us-qwerty',
  });
  const publicDir = mkdtempSync(join(tmpdir(), 'farview-public-'));
  writeFileSync(join(publicDir, 'index.html'), '<title>farview</title>');

  const app = createApp({
    machines: [machine('on', hostPort), machine('off', closedPort)],
    auth: new Auth(PASSWORD),
    guacd: { host: '127.0.0.1', port: guacdPort },
    publicDir,
    heartbeatMs,
  });
  base = `127.0.0.1:${await listen(app)}`;

  const response = await login(PASSWORD);
  cookie = response.headers.get('set-cookie')!.split(';')[0]!;
};

beforeEach(() => start());

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
});

const login = (password: unknown, headers: Record<string, string> = {}) =>
  fetch(`http://${base}/api/login`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', ...headers },
    body: JSON.stringify({ password }),
  });

const connect = (id: string, { headers = {}, autoPong = true } = {}) => {
  const socket = new WebSocket(`ws://${base}/api/connect/${id}?undefined`, 'guacamole', {
    headers: { cookie, origin: `http://${base}`, ...headers },
    autoPong,
  });
  cleanups.push(() => socket.terminate());
  const state = {
    text: '',
    status: 0,
    close: undefined as { code: number; reason: string } | undefined,
  };
  socket.on('message', (data) => (state.text += String(data)));
  socket.on('close', (code, reason) => (state.close = { code, reason: String(reason) }));
  socket.on('unexpected-response', (_request, response) => {
    state.status = response.statusCode!;
    response.resume();
  });
  socket.on('error', () => {});
  return { socket, state };
};

describe('login', () => {
  it('sets a cookie that scripts and other sites cannot use', async () => {
    const header = (await login(PASSWORD)).headers.get('set-cookie');
    expect(header).toMatch(/HttpOnly/i);
    expect(header).toMatch(/SameSite=Strict/i);
    expect(header).toMatch(/Secure/i);
  });

  it('answers 401 for a wrong password and 429 once locked', async () => {
    for (let i = 0; i < 5; i++) expect((await login('wrong')).status).toBe(401);
    expect((await login(PASSWORD)).status).toBe(429);
  });

  it('cannot be locked by another site or by requests without a password', async () => {
    for (let i = 0; i < 6; i++) {
      expect((await login('wrong', { origin: 'https://evil.example' })).status).toBe(403);
      expect((await login(undefined)).status).toBe(400);
    }
    expect((await login(PASSWORD, { origin: `http://${base}` })).status).toBe(204);
  });
});

describe('machine list', () => {
  const get = async (path: string, headers: Record<string, string> = { cookie }) =>
    fetch(`http://${base}${path}`, { headers });

  it('needs a session', async () => {
    expect((await get('/api/machines', {})).status).toBe(401);
    expect((await get('/api/machines/online', {})).status).toBe(401);
    await fetch(`http://${base}/api/logout`, { method: 'POST', headers: { cookie } });
    expect((await get('/api/machines')).status).toBe(401);
  });

  it('names the machines without addresses or credentials', async () => {
    expect(await (await get('/api/machines')).json()).toEqual([
      { id: 'on', name: 'ON', protocol: 'rdp' },
      { id: 'off', name: 'OFF', protocol: 'rdp' },
    ]);
  });

  it('reports separately which ones answer, because that can take seconds', async () => {
    expect(await (await get('/api/machines/online')).json()).toEqual(['on']);
  });
});

describe('page', () => {
  it('is served with headers that stop other sites from framing it', async () => {
    const response = await fetch(`http://${base}/`);
    expect(await response.text()).toContain('farview');
    expect(response.headers.get('content-security-policy')).toContain("frame-ancestors 'none'");
  });
});

describe('screen connection', () => {
  it('is refused without a session, from another site, or for an unknown machine', async () => {
    const refused = async (id: string, headers: Record<string, string>) => {
      const { state } = connect(id, { headers });
      return until(() => state.status);
    };
    expect(await refused('on', { cookie: '' })).toBe(401);
    expect(await refused('on', { origin: 'https://evil.example' })).toBe(403);
    expect(await refused('nope', {})).toBe(404);
    expect(guacd.received).toEqual([]);
  });

  it('hands guacd the stored credentials in the order it asks for them', async () => {
    connect('on');
    expect(await until(() => guacd.find('connect'))).toEqual([
      'connect',
      'VERSION_1_5_0',
      'machine-secret',
      '127.0.0.1',
      '',
    ]);
    expect(guacd.find('select')).toEqual(['select', 'rdp']);
    expect(guacd.find('size')).toBeDefined();
  });

  it('relays both ways and never shows the browser the handshake', async () => {
    const { socket, state } = connect('on');
    await until(() => state.text);
    guacd.socket!.write(encode('clipboard', 'ção 🖥'));
    await until(() => state.text.includes('🖥;'));
    expect(new InstructionParser().push(state.text)).toEqual([
      ['', '$connection'],
      ['clipboard', 'ção 🖥'],
    ]);

    socket.send(encode('key', 65, 1));
    expect(await until(() => guacd.find('key'))).toEqual(['key', '65', '1']);
  });

  it('keeps what guacd sends together with the end of the handshake', async () => {
    guacd.afterReady = encode('size', 0, 800, 600) + encode('nop') + '4.sy';
    const { state } = connect('on');
    await until(() => guacd.find('connect'));
    guacd.socket!.write('nc,1.1;');
    await until(() => state.text.includes('sync'));
    expect(new InstructionParser().push(state.text)).toEqual([
      ['', '$connection'],
      ['size', '0', '800', '600'],
      ['nop'],
      ['sync', '1'],
    ]);
  });

  it('keeps a character intact when the network splits it', async () => {
    const { state } = connect('on');
    await until(() => state.text);
    const bytes = Buffer.from(encode('name', '🖥'));
    guacd.socket!.setNoDelay(true);
    guacd.socket!.write(bytes.subarray(0, 11));
    await new Promise((resolve) => setTimeout(resolve, 50));
    guacd.socket!.write(bytes.subarray(11));
    await until(() => state.text.includes('🖥;'));
    expect(state.text).not.toContain('\uFFFD');
  });

  it('answers tunnel pings itself', async () => {
    const { socket, state } = connect('on');
    await until(() => state.text);
    socket.send(encode('', 'ping', 123) + encode('key', 66, 1));
    await until(() => state.text.includes(encode('', 'ping', 123)));
    await until(() => guacd.find('key'));
    expect(guacd.find('')).toBeUndefined();
  });

  it('reports a machine that is off instead of hanging', async () => {
    const { state } = connect('off');
    const close = await until(() => state.close);
    expect(close.reason).toBe('9001');
    expect(guacd.received).toEqual([]);
  });

  it('ignores what the browser sends before the handshake ends', async () => {
    // Otherwise it could answer guacd's question itself, and pick any host.
    guacd.answerDelayMs = 50;
    const { socket, state } = connect('on');
    socket.on('open', () => {
      const flood = setInterval(() => {
        if (state.text || socket.readyState !== socket.OPEN) return clearInterval(flood);
        socket.send(encode('connect', 'VERSION_1_5_0', '', '203.0.113.6', ''));
      }, 0);
    });
    await until(() => state.text);
    // guacd obeys the first connect and ignores any that come after it.
    const opcodes = guacd.received.map(([opcode]) => opcode);
    expect(opcodes.slice(0, 6)).toEqual(['select', 'size', 'audio', 'video', 'image', 'connect']);
    expect(guacd.find('connect')?.[3]).toBe('127.0.0.1');
    socket.send(encode('key', 65, 1));
    await until(() => guacd.find('key'));
  });

  it('ends an open screen after signing out', async () => {
    await start(FAST_HEARTBEAT_MS);
    const { state } = connect('on');
    await until(() => state.text);
    await fetch(`http://${base}/api/logout`, { method: 'POST', headers: { cookie } });
    await until(() => state.close);
    await until(() => guacd.closed);
  });

  it('closes on malformed input from the browser', async () => {
    const { socket, state } = connect('on');
    await until(() => state.text);
    socket.send('garbage');
    await until(() => state.close);
    await until(() => guacd.closed);
  });

  it('ends the remote session when the browser goes away, and the reverse', async () => {
    const first = connect('on');
    await until(() => first.state.text);
    first.socket.close();
    await until(() => guacd.closed);

    const second = connect('on');
    await until(() => second.state.text);
    guacd.socket!.end();
    await until(() => second.state.close);
  });

  it('drops a browser that stopped answering, such as a sleeping phone', async () => {
    await start(FAST_HEARTBEAT_MS);
    const { state } = connect('on', { autoPong: false });
    await until(() => state.text);
    await until(() => guacd.closed);
  });
});
