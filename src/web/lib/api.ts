export interface Machine {
  id: string;
  name: string;
  protocol: 'rdp' | 'vnc';
}

export type LoginResult = 'ok' | 'wrong' | 'locked';

/** The session is missing or has expired. */
export class SignedOutError extends Error {}

export const login = async (password: string): Promise<LoginResult> => {
  const response = await fetch('/api/login', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ password }),
  });
  if (response.ok) return 'ok';
  if (response.status === 401) return 'wrong';
  if (response.status === 429) return 'locked';
  throw new Error(`Login failed with status ${response.status}`);
};

export const logout = async (): Promise<void> => {
  const response = await fetch('/api/logout', { method: 'POST' });
  if (!response.ok) throw new Error(`Logout failed with status ${response.status}`);
};

const getJson = async <T>(path: string): Promise<T> => {
  const response = await fetch(path);
  if (response.status === 401) throw new SignedOutError();
  if (!response.ok) throw new Error(`${path} failed with status ${response.status}`);
  return response.json() as Promise<T>;
};

export const listMachines = (): Promise<Machine[]> => getJson('/api/machines');

/** Ids of the machines that answer. Takes seconds when one is off. */
export const listOnlineIds = (): Promise<string[]> => getJson('/api/machines/online');
