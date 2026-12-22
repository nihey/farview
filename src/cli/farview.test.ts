import { execFile } from 'node:child_process';
import { once } from 'node:events';
import {
  chmodSync,
  existsSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import net, { type AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';

const CLI = join(import.meta.dirname, '../../bin/farview');

/** Stands in for Remmina: logs its arguments and, when given a password, its input. */
const FAKE_REMMINA = `#!/bin/sh
PATH=/usr/bin:/bin
echo "$*" >> "$LOG.args"
case "$*" in *--update-profile*) cat >> "$LOG.stdin" ;; esac
`;

let host: net.Server;
let port: number;
let dir: string;

const machine = (id: string, extra: object) => ({
  id,
  name: id.toUpperCase(),
  protocol: 'rdp',
  host: '127.0.0.1',
  port,
  username: 'user',
  password: 'machine-secret',
  ...extra,
});

beforeAll(async () => {
  host = net.createServer((socket) => socket.on('error', () => {})).listen(0, '127.0.0.1');
  await once(host, 'listening');
  port = (host.address() as AddressInfo).port;
});
afterAll(() => host.close());

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'farview-cli-'));
  writeFileSync(join(dir, 'remmina'), FAKE_REMMINA);
  chmodSync(join(dir, 'remmina'), 0o755);
  writeFileSync(
    join(dir, 'machines.json'),
    JSON.stringify([
      machine('linux', {}),
      machine('mac', { protocol: 'vnc' }),
      machine('off', { port: 1 }),
    ]),
  );
});

const farview = (...args: string[]) =>
  new Promise<{ code: number; out: string; err: string }>((resolve) => {
    const env = {
      PATH: dir,
      HOME: dir,
      LOG: join(dir, 'log'),
      FARVIEW_MACHINES: join(dir, 'machines.json'),
    };
    execFile(CLI, args, { env }, (error, out, err) =>
      resolve({ code: Number(error?.code ?? 0), out, err }),
    );
  });

const profile = (id: string) => join(dir, `.local/share/farview/${id}.remmina`);
const logged = (kind: 'args' | 'stdin') => readFileSync(join(dir, `log.${kind}`), 'utf8');
const untilOpened = async () => {
  for (let i = 0; i < 200; i++) {
    if (existsSync(join(dir, 'log.args')) && / -c |^-c /m.test(logged('args'))) return;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error('Remmina was not asked to connect');
};

describe('farview command', () => {
  it('lists the computers and which ones answer', async () => {
    const { code, out } = await farview();
    expect(code).toBe(0);
    expect(out).toMatch(/^linux\s+LINUX\s+ready$/m);
    expect(out).toMatch(/^off\s+OFF\s+not answering$/m);
  });

  it('opens a window with a private profile and returns to the prompt', async () => {
    expect((await farview('linux')).code).toBe(0);
    await untilOpened();
    expect(logged('args')).toContain(`-c ${profile('linux')}`);
    expect(statSync(profile('linux')).mode & 0o777).toBe(0o600);
    const content = readFileSync(profile('linux'), 'utf8');
    expect(content).toMatch(/^protocol=RDP$/m);
    expect(content).toContain(`server=127.0.0.1:${port}`);
    expect(content).toMatch(/^username=user$/m);
  });

  it('hands over the password only through standard input', async () => {
    await farview('mac');
    await untilOpened();
    expect(logged('stdin')).toBe('machine-secret\n');
    expect(logged('args')).not.toContain('machine-secret');
    expect(readFileSync(profile('mac'), 'utf8')).not.toContain('machine-secret');
    expect(readFileSync(profile('mac'), 'utf8')).toMatch(/^protocol=VNC$/m);
  });

  it('keeps the window settings Remmina saved in the profile', async () => {
    await farview('linux');
    const content = readFileSync(profile('linux'), 'utf8');
    writeFileSync(
      profile('linux'),
      content.replace(/^viewmode=.*$/m, 'viewmode=4').replace('user', 'old'),
    );
    await farview('linux');
    const updated = readFileSync(profile('linux'), 'utf8');
    expect(updated).toMatch(/^viewmode=4$/m);
    expect(updated).toMatch(/^username=user$/m);
  });

  it('opens in full screen on request', async () => {
    await farview('linux', '--fullscreen');
    await untilOpened();
    expect(logged('args')).toContain('--enable-fullscreen');
  });

  it('says so when Remmina fails, without showing the password', async () => {
    writeFileSync(join(dir, 'remmina'), '#!/bin/sh\nexit 3\n');
    const { code, err } = await farview('linux');
    expect(code).toBe(1);
    expect(err).toMatch(/^farview: Remmina could not save the settings for LINUX/);
    expect(err).not.toMatch(/machine-secret|Traceback/);
  });

  it('says how to install Remmina when it is missing', async () => {
    rmSync(join(dir, 'remmina'));
    const { code, err } = await farview('linux');
    expect(code).toBe(1);
    expect(err).toMatch(/apt install remmina remmina-plugin-rdp remmina-plugin-vnc/);
  });

  it('explains what is wrong instead of opening a window', async () => {
    const off = await farview('off');
    expect(off).toMatchObject({ code: 1, out: '' });
    expect(off.err).toMatch(/OFF is not answering/);

    const unknown = await farview('nope');
    expect(unknown.code).toBe(1);
    expect(unknown.err).toMatch(/nope.*linux, mac, off/s);

    writeFileSync(join(dir, 'machines.json'), '[{"password": "machine-secret"');
    const broken = await farview('linux');
    expect(broken.code).toBe(1);
    expect(broken.err).toMatch(/not valid JSON/);
    expect(broken.err).not.toMatch(/machine-secret|Traceback/);
    expect(existsSync(join(dir, 'log.args'))).toBe(false);
  });
});
