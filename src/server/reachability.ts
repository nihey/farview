import net from 'node:net';

export interface Endpoint {
  host: string;
  port: number;
}

/** Whether something accepts TCP connections at the endpoint. */
export const isReachable = ({ host, port }: Endpoint, timeoutMs = 3000): Promise<boolean> =>
  new Promise((resolve) => {
    const socket = net.connect({ host, port, timeout: timeoutMs });
    const finish = (reachable: boolean) => {
      socket.destroy();
      resolve(reachable);
    };
    socket.once('connect', () => finish(true));
    socket.once('timeout', () => finish(false));
    socket.once('error', () => finish(false));
  });
