import {
  ArrowLeft,
  ClipboardPaste,
  Command,
  Hand,
  Keyboard,
  Maximize,
  MousePointer2,
  ZoomIn,
} from 'lucide-react';
import { useEffect, useRef, useState, type ComponentProps } from 'react';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import type { Machine } from '@/lib/api';
import { describeFailure } from '@/lib/failure';
import { RemoteScreen, type TouchMode } from '@/lib/remote-screen';
import { SHORTCUTS } from '@/lib/shortcuts';

const ZOOM_LEVELS = [1, 2, 3];

type Status = { is: 'connecting' } | { is: 'connected' } | { is: 'ended'; code: number };

interface ViewerProps {
  machine: Machine;
  /** Called when the connection ends, so an expired session leads back to the login. */
  onFailed: () => Promise<void>;
}

export const Viewer = ({ machine, onFailed }: ViewerProps) => {
  const stage = useRef<HTMLDivElement>(null);
  const typing = useRef<HTMLTextAreaElement>(null);
  const screen = useRef<RemoteScreen>(null);
  const [status, setStatus] = useState<Status>({ is: 'connecting' });
  const [attempt, setAttempt] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [touchMode, setTouchMode] = useState<TouchMode>('trackpad');

  // Browsers only combine dead keys (´ + a) inside a text field, so typing goes through a
  // hidden one. On a phone, focusing it opens the on-screen keyboard; the button does that.
  const focusStage = () => {
    const hasRealKeyboard = window.matchMedia('(pointer: fine)').matches;
    (hasRealKeyboard ? typing : stage).current?.focus({ preventScroll: true });
  };

  useEffect(() => {
    setStatus({ is: 'connecting' });
    const remote = new RemoteScreen(stage.current!, machine.id, {
      onShown: () => setStatus({ is: 'connected' }),
      onEnded: (code) => {
        setStatus({ is: 'ended', code });
        void onFailed();
      },
    });
    screen.current = remote;
    focusStage();
    return () => remote.disconnect();
  }, [machine.id, attempt, onFailed]);

  useEffect(() => screen.current?.setZoom(zoom), [zoom, attempt]);
  useEffect(() => screen.current?.setTouchMode(touchMode), [touchMode, attempt]);

  const toggleFullscreen = async () => {
    if (document.fullscreenElement) return document.exitFullscreen();
    // The whole document, because menus open outside this component.
    await document.documentElement.requestFullscreen();
    // Chromium only: sends Esc, Alt+Tab and Ctrl+W to the remote computer too.
    await (navigator as { keyboard?: { lock?: () => Promise<void> } }).keyboard?.lock?.();
    focusStage();
  };

  return (
    <div
      style={{ viewTransitionName: 'screen' }}
      className="fixed inset-0 flex flex-col bg-black text-white"
    >
      <div
        role="toolbar"
        aria-label={`Controls for ${machine.name}`}
        className="flex shrink-0 items-center bg-foreground px-1 sm:gap-1 sm:px-2 py-1 pt-[max(0.25rem,env(safe-area-inset-top))]"
      >
        <Tool label="All computers" onClick={() => (window.location.hash = '')}>
          <ArrowLeft />
        </Tool>
        <span className="mr-auto truncate px-1 font-medium">{machine.name}</span>

        <Tool
          label={touchMode === 'trackpad' ? 'Touch works as a trackpad' : 'Touch clicks directly'}
          className="pointer-fine:hidden"
          onClick={() => setTouchMode(touchMode === 'trackpad' ? 'direct' : 'trackpad')}
        >
          {touchMode === 'trackpad' ? <MousePointer2 /> : <Hand />}
        </Tool>
        <Tool
          label="Show keyboard"
          className="pointer-fine:hidden"
          onClick={() => typing.current?.focus()}
        >
          <Keyboard />
        </Tool>
        <Tool
          label={`Zoom, now ${zoom}×`}
          onClick={() => {
            setZoom(ZOOM_LEVELS[(ZOOM_LEVELS.indexOf(zoom) + 1) % ZOOM_LEVELS.length]!);
            focusStage();
          }}
        >
          <ZoomIn />
        </Tool>
        <Tool
          label="Send my clipboard"
          onClick={() => {
            void screen.current?.pushClipboard().catch(() => {});
            focusStage();
          }}
        >
          <ClipboardPaste />
        </Tool>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Tool label="Send keys">
              <Command />
            </Tool>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="end"
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              focusStage();
            }}
          >
            {SHORTCUTS[machine.protocol].map(({ label, keysyms }) => (
              <DropdownMenuItem key={label} onSelect={() => screen.current?.pressKeys(keysyms)}>
                {label}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
        {/* iPhones do not have it. */}
        {document.fullscreenEnabled && (
          <Tool label="Full screen" onClick={() => void toggleFullscreen()}>
            <Maximize />
          </Tool>
        )}
      </div>

      <div className="relative min-h-0 flex-1">
        <div
          ref={stage}
          tabIndex={0}
          aria-label={`Screen of ${machine.name}`}
          onMouseUp={focusStage}
          className="absolute inset-0 touch-none overflow-hidden outline-none select-none"
        >
          <textarea
            ref={typing}
            aria-label="Type on the remote computer"
            autoCapitalize="off"
            autoCorrect="off"
            autoComplete="off"
            spellCheck={false}
            tabIndex={-1}
            onInput={({ currentTarget, nativeEvent }) => {
              if (!(nativeEvent as InputEvent).isComposing) currentTarget.value = '';
            }}
            onCompositionEnd={({ currentTarget }) => (currentTarget.value = '')}
            className="absolute bottom-0 left-0 size-px resize-none opacity-0"
          />
        </div>
        {/* Outside the stage, which takes over every touch. */}
        {status.is !== 'connected' && (
          <div
            role="status"
            className="absolute inset-0 grid place-content-center justify-items-center gap-5 bg-black/70 px-6 text-center text-lg"
          >
            {status.is === 'connecting' ? (
              <p>Connecting to {machine.name}…</p>
            ) : (
              <>
                <p className="max-w-md text-balance">
                  {describeFailure(status.code, machine.name)}
                </p>
                <Button onClick={() => setAttempt(attempt + 1)}>Connect again</Button>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

const Tool = ({
  label,
  className = '',
  ...props
}: ComponentProps<'button'> & { label: string }) => (
  <Button
    variant="ghost"
    size="icon"
    aria-label={label}
    title={label}
    className={`size-9 text-white sm:size-10 hover:bg-white/15 hover:text-white ${className}`}
    {...props}
  />
);
