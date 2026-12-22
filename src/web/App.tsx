import { useCallback, useEffect, useState } from 'react';
import { flushSync } from 'react-dom';
import { LoginForm } from '@/components/LoginForm';
import { MachineList } from '@/components/MachineList';
import { Viewer } from '@/components/Viewer';
import { listMachines, logout, SignedOutError, type Machine } from '@/lib/api';

const REFRESH_MS = 10_000;

const openMachineId = () => window.location.hash.slice(1);

export const App = () => {
  const [signedOut, setSignedOut] = useState(false);
  const [machines, setMachines] = useState<Machine[] | null>(null);
  const [unreachable, setUnreachable] = useState(false);
  const [openId, setOpenId] = useState(openMachineId);

  const refresh = useCallback(async () => {
    try {
      setMachines(await listMachines());
      setSignedOut(false);
      setUnreachable(false);
    } catch (error) {
      if (error instanceof SignedOutError) setSignedOut(true);
      else setUnreachable(true);
    }
  }, []);

  // The open computer lives in the address, so the back button and reloading work.
  useEffect(() => {
    const onHashChange = () => {
      const update = () => flushSync(() => setOpenId(openMachineId()));
      if (document.startViewTransition) document.startViewTransition(update);
      else update();
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const open = signedOut ? undefined : machines?.find((machine) => machine.id === openId);

  useEffect(() => {
    void refresh();
    if (signedOut || open) return;
    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh, signedOut, open?.id]);

  if (signedOut) return <LoginForm onSignedIn={refresh} />;
  if (open) return <Viewer key={open.id} machine={open} onFailed={refresh} />;
  return (
    <MachineList
      machines={machines}
      unreachable={unreachable}
      onSignOut={async () => {
        await logout();
        setSignedOut(true);
      }}
    />
  );
};
