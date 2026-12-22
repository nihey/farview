import { z } from 'zod';
import { createApp } from './app.js';
import { Auth } from './auth.js';
import { loadMachines } from './machines.js';

const port = z.coerce.number().int().min(1).max(65535);
const environment = z.object({
  FARVIEW_PASSWORD: z.string(),
  FARVIEW_HOST: z.string().default('127.0.0.1'),
  FARVIEW_PORT: port.default(8470),
  FARVIEW_MACHINES: z.string().default('machines.json'),
  GUACD_HOST: z.string().default('127.0.0.1'),
  GUACD_PORT: port.default(4822),
});

const start = (): void => {
  const parsed = environment.safeParse(process.env);
  if (!parsed.success) throw new Error(`Invalid settings:\n${z.prettifyError(parsed.error)}`);
  const env = parsed.data;

  const server = createApp({
    machines: loadMachines(env.FARVIEW_MACHINES),
    auth: new Auth(env.FARVIEW_PASSWORD),
    guacd: { host: env.GUACD_HOST, port: env.GUACD_PORT },
    publicDir: new URL('../web', import.meta.url).pathname,
  });
  server.listen(env.FARVIEW_PORT, env.FARVIEW_HOST, () => {
    console.log(`farview is listening on http://${env.FARVIEW_HOST}:${env.FARVIEW_PORT}`);
  });

  // Open screens would otherwise keep the process alive until it is killed.
  for (const signal of ['SIGINT', 'SIGTERM'] as const) process.on(signal, () => process.exit(0));
};

try {
  start();
} catch (error) {
  console.error(error instanceof Error ? error.message : error);
  process.exit(1);
}
