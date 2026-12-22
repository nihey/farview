import { createServer, STATUS_CODES, type IncomingMessage, type Server } from 'node:http';
import express, { type RequestHandler } from 'express';
import { WebSocketServer, type WebSocket } from 'ws';
import { SESSION_LIFETIME_MS, type Auth } from './auth.js';
import { toPublicMachine, type Machine } from './machines.js';
import { isReachable, type Endpoint } from './reachability.js';
import { openTunnel } from './tunnel.js';

const SESSION_COOKIE = 'farview_session';
const CONNECT_PATH = /^\/api\/connect\/([a-z0-9-]+)$/;
const CLOSE_SIGNED_OUT = 4001;
const MAX_MESSAGE_BYTES = 4 * 1024 * 1024;

const SECURITY_HEADERS = {
  'Content-Security-Policy': [
    "default-src 'self'",
    "img-src 'self' data: blob:",
    "style-src 'self' 'unsafe-inline'",
    "frame-ancestors 'none'",
  ].join('; '),
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
};

export interface AppOptions {
  machines: Machine[];
  auth: Auth;
  guacd: Endpoint;
  publicDir: string;
  heartbeatMs?: number;
}

export const createApp = ({
  machines,
  auth,
  guacd,
  publicDir,
  heartbeatMs = 15_000,
}: AppOptions): Server => {
  const app = express();
  app.disable('x-powered-by');
  app.use((_request, response, next) => {
    response.set(SECURITY_HEADERS);
    next();
  });
  app.use(express.json({ limit: '4kb' }));

  const requireSession: RequestHandler = (request, response, next) => {
    if (auth.check(sessionToken(request))) next();
    else response.sendStatus(401);
  };

  app.get('/health', (_request, response) => {
    response.json({ status: 'ok' });
  });

  app.post('/api/login', (request, response) => {
    // Only real attempts may count towards the lock, or any web page could lock the owner out.
    if (request.headers.origin && !isSameOrigin(request)) return void response.sendStatus(403);
    const password: unknown = request.body?.password;
    if (typeof password !== 'string') return void response.sendStatus(400);
    const token = auth.login(password);
    if (token === 'locked') return void response.sendStatus(429);
    if (token === null) return void response.sendStatus(401);
    response.cookie(SESSION_COOKIE, token, {
      httpOnly: true,
      sameSite: 'strict',
      secure: true,
      maxAge: SESSION_LIFETIME_MS,
    });
    response.sendStatus(204);
  });

  app.post('/api/logout', (request, response) => {
    auth.logout(sessionToken(request));
    response.clearCookie(SESSION_COOKIE).sendStatus(204);
  });

  app.get('/api/machines', requireSession, (_request, response) => {
    response.json(machines.map(toPublicMachine));
  });

  app.get('/api/machines/online', requireSession, async (_request, response) => {
    const reachable = await Promise.all(machines.map((machine) => isReachable(machine)));
    response.json(machines.filter((_machine, index) => reachable[index]).map(({ id }) => id));
  });

  app.use(express.static(publicDir));

  const server = createServer(app);
  const sockets = new WebSocketServer({
    noServer: true,
    maxPayload: MAX_MESSAGE_BYTES,
    handleProtocols: () => 'guacamole',
  });

  server.on('upgrade', (request, socket, head) => {
    const refuse = (status: number) =>
      socket.end(`HTTP/1.1 ${status} ${STATUS_CODES[status]}\r\nConnection: close\r\n\r\n`);
    socket.on('error', () => socket.destroy());

    // Browsers let any site open a WebSocket here, so check who is asking.
    if (!isSameOrigin(request)) return refuse(403);
    const token = sessionToken(request);
    if (!auth.check(token)) return refuse(401);
    const id = CONNECT_PATH.exec(request.url?.split('?')[0] ?? '')?.[1];
    const machine = machines.find((candidate) => candidate.id === id);
    if (!machine) return refuse(404);

    sockets.handleUpgrade(request, socket, head, (browser) => {
      keepAlive(browser, heartbeatMs, () => auth.check(token));
      void openTunnel(browser, machine, guacd);
    });
  });

  return server;
};

const sessionToken = (request: IncomingMessage): string | undefined =>
  request.headers.cookie
    ?.split(';')
    .map((pair) => pair.trim().split('='))
    .find(([name]) => name === SESSION_COOKIE)?.[1];

const isSameOrigin = ({ headers }: IncomingMessage): boolean =>
  URL.parse(headers.origin ?? '')?.host === headers.host;

/** Drops a browser that vanished without closing or whose session ended. */
const keepAlive = (browser: WebSocket, intervalMs: number, isSignedIn: () => boolean): void => {
  let answered = true;
  browser.on('pong', () => (answered = true));
  browser.on('error', () => browser.terminate());
  const timer = setInterval(() => {
    if (!isSignedIn()) return browser.close(CLOSE_SIGNED_OUT);
    if (!answered) return browser.terminate();
    answered = false;
    browser.ping();
  }, intervalMs);
  browser.on('close', () => clearInterval(timer));
};
