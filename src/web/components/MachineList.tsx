import { Button } from '@/components/ui/button';
import type { Machine } from '@/lib/api';
import { cn } from 'cn';

interface MachineListProps {
  machines: Machine[] | null;
  /** Null until the first check has finished. */
  onlineIds: string[] | null;
  unreachable: boolean;
  onSignOut: () => void;
}

export const MachineList = ({ machines, onlineIds, unreachable, onSignOut }: MachineListProps) => (
  <main className="mx-auto max-w-5xl px-6 pb-16">
    <header className="flex items-center justify-between py-6">
      <h1 className="text-3xl font-semibold tracking-tight">farview</h1>
      <Button variant="ghost" onClick={onSignOut}>
        Sign out
      </Button>
    </header>

    {unreachable && (
      <p role="alert" className="mb-6 text-destructive">
        The farview server is not answering. Trying again every few seconds.
      </p>
    )}

    {machines?.length === 0 && (
      <p className="max-w-prose text-lg">
        No computers yet. Add one to <code>machines.json</code> on the farview server, then restart
        it.
      </p>
    )}

    <ul className="grid gap-x-8 gap-y-10 sm:grid-cols-2">
      {machines?.map((machine) => (
        <li key={machine.id}>
          <Screen
            machine={machine}
            state={!onlineIds ? 'checking' : onlineIds.includes(machine.id) ? 'online' : 'offline'}
          />
        </li>
      ))}
    </ul>
  </main>
);

const STATE_LABELS = {
  checking: 'Checking…',
  online: 'Open screen',
  offline: 'Not answering. It may be off or asleep.',
};

interface ScreenProps {
  machine: Machine;
  state: keyof typeof STATE_LABELS;
}

/** A computer drawn as its monitor: lit when it answers, dark when it does not. */
const Screen = ({ machine: { id, name }, state }: ScreenProps) => {
  const Tag = state === 'offline' ? 'div' : 'a';
  const lit = state === 'online';
  return (
    <Tag
      {...(Tag === 'a' && { href: `#${id}` })}
      className="group block rounded-xl outline-offset-4 focus-visible:outline-3 focus-visible:outline-lit"
    >
      <div
        className={cn(
          'flex aspect-16/10 flex-col justify-end rounded-xl p-6 text-white transition-colors',
          lit ? 'bg-lit group-hover:bg-[#1c3ab8]' : 'bg-unlit',
        )}
      >
        <span className="text-4xl font-semibold tracking-tight text-balance">{name}</span>
        <span className="mt-1 text-lg text-white/85">{STATE_LABELS[state]}</span>
      </div>
      <div
        className={cn('mx-auto mt-2 h-1.5 w-1/3 rounded-full', lit ? 'bg-foreground' : 'bg-input')}
      />
    </Tag>
  );
};
