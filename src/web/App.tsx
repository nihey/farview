import { useCallback, useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { LoginForm } from '@/components/LoginForm';
import { MachineList } from '@/components/MachineList';
import { Viewer } from '@/components/Viewer';
import { listMachines, listOnlineIds, logout, SignedOutError, type Machine } from '@/lib/api';

/** Each check leaves a line in the log of a GNOME computer, so do not hurry. */
const REFRESH_MS = 30_000;

const openMachineId = () => window.location.hash.slice(1);

export const App = () => {
  const [signedOut, setSignedOut] = useState(false);
  const [machines, setMachines] = useState<Machine[] | null>(null);
  const [onlineIds, setOnlineIds] = useState<string[] | null>(null);
  const [unreachable, setUnreachable] = useState(false);
  const [openId, setOpenId] = useState(openMachineId);

  /** Answers to requests made before signing out must not bring the list back. */
  const visit = useRef(0);

  const refresh = useCallback(async () => {
    const current = visit.current;
    const ifCurrent = (update: () => void) => {
      if (visit.current === current) update();
    };
    try {
      const list = await listMachines();
      ifCurrent(() => {
        setMachines(list);
        setSignedOut(false);
        setUnreachable(false);
      });
      // Not awaited: a computer that is off would hold up everything else.
      listOnlineIds().then(
        (ids) => ifCurrent(() => setOnlineIds(ids)),
        () => {},
      );
    } catch (error) {
      ifCurrent(() => {
        if (error instanceof SignedOutError) setSignedOut(true);
        else setUnreachable(true);
      });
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
    if (signedOut) return;
    void refresh();
    if (open) return;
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
      onlineIds={onlineIds}
      unreachable={unreachable}
      onSignOut={async () => {
        visit.current += 1;
        try {
          await logout();
          setSignedOut(true);
          setOnlineIds(null);
        } catch {
          setUnreachable(true);
        }
      }}
    />
  );
};
