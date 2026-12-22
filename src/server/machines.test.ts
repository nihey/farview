import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { connectionSettings, loadMachines, toPublicMachine } from './machines.js';

const linux = {
  id: 'linux',
  name: 'Linux',
  protocol: 'rdp',
  host: '192.0.2.10',
  username: 'user',
  password: 'secret',
};
const FINGERPRINT = `sha256:${Array(32).fill('ab').join(':')}`;
const mac = { ...linux, id: 'mac', name: 'Mac', protocol: 'vnc', host: '192.0.2.11' };

const load = (content: unknown) => {
  const path = join(mkdtempSync(join(tmpdir(), 'farview-')), 'machines.json');
  writeFileSync(path, typeof content === 'string' ? content : JSON.stringify(content));
  return loadMachines(path);
};

describe('loadMachines', () => {
  it('fills in the default port of each protocol', () => {
    expect(load([linux, mac]).map((m) => m.port)).toEqual([3389, 5900]);
  });

  it('names the field that is wrong', () => {
    expect(() => load([{ ...linux, host: undefined }])).toThrow(/host/);
    expect(() => load([{ ...linux, protocol: 'ssh' }])).toThrow(/protocol/);
    expect(() => load([{ ...linux, id: '../x' }])).toThrow(/id/);
  });

  it('rejects duplicate ids', () => {
    expect(() => load([linux, linux])).toThrow(/duplicate.*linux/i);
  });

  it('does not print the file content when the JSON is broken', () => {
    expect(() => load('[{"password": "secret"')).toThrow(/not valid JSON/);
    try {
      load('[{"password": secret}]');
    } catch (error) {
      expect(String(error)).not.toContain('secret');
    }
  });
});

describe('toPublicMachine', () => {
  it('exposes only what the browser needs', () => {
    expect(toPublicMachine(load([linux])[0]!)).toEqual({
      id: 'linux',
      name: 'Linux',
      protocol: 'rdp',
    });
  });
});

describe('connectionSettings', () => {
  it('uses NLA for RDP, which GNOME requires', () => {
    expect(connectionSettings(load([linux])[0]!)).toMatchObject({
      hostname: '192.0.2.10',
      port: '3389',
      username: 'user',
      password: 'secret',
      security: 'nla',
      'ignore-cert': 'true',
    });
  });

  it('verifies the certificate when a fingerprint is configured', () => {
    const settings = connectionSettings(load([{ ...linux, certFingerprint: FINGERPRINT }])[0]!);
    expect(settings['cert-fingerprints']).toBe(FINGERPRINT);
    expect(settings['ignore-cert']).toBeUndefined();
    const bare = FINGERPRINT.replace('sha256:', '');
    expect(() => load([{ ...linux, certFingerprint: bare }])).toThrow(/sha256/);
  });

  it('tells guacd the keyboard layout of an RDP host', () => {
    const machine = load([{ ...linux, keyboardLayout: 'pt-br-qwerty' }])[0]!;
    expect(connectionSettings(machine)['server-layout']).toBe('pt-br-qwerty');
    expect(connectionSettings(load([linux])[0]!)['server-layout']).toBe('en-us-qwerty');
    expect(() => load([{ ...linux, keyboardLayout: 'br' }])).toThrow(/keyboardLayout/);
  });

  it('sends the VNC user name and password', () => {
    const settings = connectionSettings(load([mac])[0]!);
    expect(settings).toMatchObject({ port: '5900', username: 'user', password: 'secret' });
    expect(settings.security).toBeUndefined();
  });
});
