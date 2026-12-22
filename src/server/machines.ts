import { readFileSync } from 'node:fs';
import { z } from 'zod';

const DEFAULT_PORTS = { rdp: 3389, vnc: 5900 } as const;

/** The layouts guacd can translate keys for. */
const KEYBOARD_LAYOUTS = [
  'cs-cz-qwertz',
  'da-dk-qwerty',
  'de-ch-qwertz',
  'de-de-qwertz',
  'en-gb-qwerty',
  'en-us-qwerty',
  'es-es-qwerty',
  'fr-be-azerty',
  'fr-ca-qwerty',
  'fr-ch-qwertz',
  'fr-fr-azerty',
  'hu-hu-qwertz',
  'it-it-qwerty',
  'ja-jp-qwerty',
  'no-no-qwerty',
  'pl-pl-qwerty',
  'pt-br-qwerty',
  'pt-pt-qwerty',
  'ro-ro-qwerty',
  'sv-se-qwerty',
  'tr-tr-qwerty',
] as const;

const machineSchema = z
  .strictObject({
    id: z.string().regex(/^[a-z0-9-]+$/, 'use lowercase letters, digits and dashes'),
    name: z.string().min(1),
    protocol: z.enum(['rdp', 'vnc']),
    host: z.string().min(1),
    port: z.number().int().min(1).max(65535).optional(),
    username: z.string().min(1),
    password: z.string().min(1),
    /** RDP only: `sha256:ab:cd:...`. Without it, the host certificate is not verified. */
    certFingerprint: z
      .string()
      .regex(/^sha256:([0-9a-f]{2}:){31}[0-9a-f]{2}$/i, 'use sha256: and 32 pairs of hex digits')
      .optional(),
    /** RDP only: the layout set on the host. A wrong one loses accents and moves symbols. */
    keyboardLayout: z.enum(KEYBOARD_LAYOUTS).default('en-us-qwerty'),
  })
  .transform((machine) => ({ ...machine, port: machine.port ?? DEFAULT_PORTS[machine.protocol] }));

export type Machine = z.infer<typeof machineSchema>;
export type PublicMachine = Pick<Machine, 'id' | 'name' | 'protocol'>;

export const loadMachines = (path: string): Machine[] => {
  const parsed = z.array(machineSchema).safeParse(readJson(path));
  if (!parsed.success) {
    throw new Error(`Invalid machine list in ${path}:\n${z.prettifyError(parsed.error)}`);
  }

  const ids = new Set<string>();
  for (const { id } of parsed.data) {
    if (ids.has(id)) throw new Error(`Duplicate machine id in ${path}: ${id}`);
    ids.add(id);
  }
  return parsed.data;
};

const readJson = (path: string): unknown => {
  const content = readFileSync(path, 'utf8');
  try {
    return JSON.parse(content);
  } catch {
    // The original message quotes the file, which holds passwords.
    throw new Error(`${path} is not valid JSON`);
  }
};

/** The only view of a machine that may leave the server. */
export const toPublicMachine = ({ id, name, protocol }: Machine): PublicMachine => ({
  id,
  name,
  protocol,
});

/** Options for guacd, by the parameter names it asks for. */
export const connectionSettings = (machine: Machine): Record<string, string> => {
  const target = {
    hostname: machine.host,
    port: String(machine.port),
    username: machine.username,
    password: machine.password,
  };
  if (machine.protocol === 'vnc') return target;

  return {
    ...target,
    security: 'nla',
    'server-layout': machine.keyboardLayout,
    'disable-audio': 'true',
    ...(machine.certFingerprint
      ? { 'cert-fingerprints': machine.certFingerprint }
      : { 'ignore-cert': 'true' }),
  };
};
