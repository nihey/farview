export interface Machine {
  id: string;
  name: string;
  protocol: 'rdp' | 'vnc';
  online: boolean;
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
  await fetch('/api/logout', { method: 'POST' });
};

export const listMachines = async (): Promise<Machine[]> => {
  const response = await fetch('/api/machines');
  if (response.status === 401) throw new SignedOutError();
  if (!response.ok) throw new Error(`Machine list failed with status ${response.status}`);
  return response.json() as Promise<Machine[]>;
};
