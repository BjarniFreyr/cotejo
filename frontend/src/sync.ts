import { useEffect, useRef, useSyncExternalStore } from 'react';

/**
 * What the windows of the program tell each other. Nothing here leaves the browser, and each window still reads from the server.
 *
 * - `changed`: something was changed, and whoever shows it reads it again.
 * - `reader`: what is open in a Reader, and what a code would go to there; null when it closes. `hello` asks for it.
 * - `order` and `answer`: the window of codes asks a Reader to do something. It is the Reader that does it, so that undoing, the
 *   sequence and the pages on the screen follow, and it refuses when what it has now is not what the other window was showing.
 */
type Message =
  | ({ type: 'changed' } & Change)
  | { type: 'hello' }
  | { type: 'reader'; from: string; state: Told | null }
  | { type: 'order'; to: string; turn: string; order: Order }
  | { type: 'answer'; turn: string; problem: string };

/** `marks` are highlights: those of a work or, without one, any. `citations` are those corrected outside the Reader. */
export type Change = { what: 'codes' | 'outbox' | 'citations' } | { what: 'marks'; work?: number };

export interface Aim {
  /** Says whether it is still the same. */
  key: string;
  /** How many highlights; 0 for a passage just marked, which is not one yet. */
  marks: number;
  text: string;
  color: string;
  codes: string[];
  /** Why it can't have codes. */
  locked: string;
}
export interface ReaderState {
  /** 0 while a work opens. */
  work: number;
  title: string;
  aim: Aim | null;
  /** Coding in sequence: a code brings the next highlight. */
  sequence: boolean;
  busy: boolean;
  error: string;
  /** The last change in the highlights of the work, when it is what undoing would undo. */
  undo: { id: number; label: string } | null;
}
type Told = ReaderState & { name: string; at: number };
export type OtherReader = Told & { id: string };

/** A code is put or taken off, and never switched: a repeated order does nothing. */
export type Order =
  | { do: 'open'; to: string }
  | { do: 'code'; aim: string; path: string; on: boolean; stay: boolean }
  | { do: 'undo'; id: number };

const channel = 'BroadcastChannel' in window ? new BroadcastChannel('cotejo') : null;
const send = (m: Message) => channel?.postMessage(m);
const ME = Math.random().toString(36).slice(2);

// --------------------------------------------------------------------------- what changed

const changes = new Set<(c: Change) => void>();
/** Tells the other windows. This one already knows. */
export const announce = (c: Change) => send({ type: 'changed', ...c });

/** Called with what another window changed. */
export function useChanges(on: (c: Change) => void) {
  const now = useRef(on);
  now.current = on;
  useEffect(() => {
    const hear = (c: Change) => now.current(c);
    changes.add(hear);
    return () => { changes.delete(hear); };
  }, []);
}

// --------------------------------------------------------------------------- the Reader of this window

export const IDLE: ReaderState = { work: 0, title: '', aim: null, sequence: false, busy: false, error: '', undo: null };

let telling: ReaderState | null = null;
let seen = Date.now();
const tell = () => {
  if (document.hasFocus()) seen = Date.now();
  send({ type: 'reader', from: ME, state: telling && { ...telling, name: window.name, at: seen } });
};
/** Tells what this Reader has; null when there is none any more. */
export function tellReader(state: ReaderState | null) {
  if (JSON.stringify(state) === JSON.stringify(telling)) return;
  telling = state;
  tell();
}
addEventListener('focus', () => { if (telling) tell(); });
addEventListener('pageshow', (e) => { if (e.persisted && telling) tell(); });
addEventListener('pagehide', () => { if (telling) send({ type: 'reader', from: ME, state: null }); });

/** Tells it whenever it changes. While a passage is being marked it changes with every word. */
export function useTellReader(state: ReaderState) {
  useEffect(() => {
    const timer = setTimeout(() => tellReader(state), 60);
    return () => clearTimeout(timer);
  });
}

/** Gives the problem, '' when the order was followed, and nothing when it is not for this part. */
type Follow = (o: Order) => string | void;
const followers = new Set<Follow>();
export function useOrders(follow: Follow) {
  const now = useRef(follow);
  now.current = follow;
  useEffect(() => {
    const hear: Follow = (o) => now.current(o);
    followers.add(hear);
    return () => { followers.delete(hear); };
  }, []);
}

// --------------------------------------------------------------------------- the Readers of the other windows

const readers = new Map<string, Told>();
const watching = new Set<() => void>();
let latest: OtherReader | null = null;
const settle = () => {
  latest = [...readers].map(([id, r]) => ({ ...r, id })).sort((a, b) => b.at - a.at)[0] ?? null;
  watching.forEach((fn) => fn());
};
const subscribe = (fn: () => void) => {
  watching.add(fn);
  send({ type: 'hello' });
  return () => { watching.delete(fn); };
};
/** The Reader the user was in last, among those of the other windows. */
export const otherReader = () => latest;
export const useOtherReader = () => useSyncExternalStore(subscribe, otherReader);

const answers = new Map<string, (problem: string) => void>();
/** Asks a Reader to do something. Gives the problem, '' when it was done or null when nobody answered: that Reader is gone. */
export function order(to: string, what: Order): Promise<string | null> {
  const turn = Math.random().toString(36).slice(2);
  return new Promise((resolve) => {
    const settled = (problem: string | null) => { clearTimeout(timer); answers.delete(turn); resolve(problem); };
    const timer = setTimeout(() => { readers.delete(to); settle(); send({ type: 'hello' }); settled(null); }, 1000);
    answers.set(turn, settled);
    send({ type: 'order', to, turn, order: what });
  });
}

// ---------------------------------------------------------------------------

channel?.addEventListener('message', ({ data: m }: MessageEvent<Message>) => {
  if (m.type === 'changed') changes.forEach((fn) => fn(m));
  else if (m.type === 'hello') { if (telling) tell(); }
  else if (m.type === 'reader') { if (m.state) readers.set(m.from, m.state); else readers.delete(m.from); settle(); }
  else if (m.type === 'answer') answers.get(m.turn)?.(m.problem);
  else if (m.to === ME) {
    const said = [...followers].map((follow) => follow(m.order)).filter((p) => typeof p === 'string');
    if (said.length) send({ type: 'answer', turn: m.turn, problem: said.find(Boolean) ?? '' });
  }
});
