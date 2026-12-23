import {
  DestroyRef,
  Injectable,
  Signal,
  WritableSignal,
  computed,
  inject,
  linkedSignal,
  signal,
  untracked,
} from '@angular/core';
import { Observable, defer, firstValueFrom } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import { withAnswerLimit } from '../../../../core/saves/answer-limit';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import { isStale } from '../../../../core/saves/save-rules';
import { SaveEnd, TrackedSave } from '../../../../core/saves/tracked-save';
import { Toasts } from '../../toast/toasts';
import { KnownState, Reading, newestVersion, withReadings } from './known-state';

const SEND_AFTER_MS = 300;

/** `checking`: no answer, so the app looks up what is saved. */
export type ImmediateSaveStatus = 'idle' | 'saving' | 'checking' | 'saved' | 'failed';

export interface ImmediateSaveOptions<State> {
  /** Unique per item and setting, such as `star-model-12`: its controls share what isn't saved yet. */
  id: string;

  /** What it is, for a message after the page was left: "Suggest tags". */
  name: string;

  /** Reads the state the server last told us. */
  current: () => State;

  /**
   * The version of the item that `current` is from, for an item whose saves are refused when they
   * start from an older version. Then the newest copy counts when two places show the same item.
   */
  version?: () => number | null;

  send: (state: State, idempotencyKey: string) => Observable<unknown>;

  /**
   * For a record with a version: reads it again, so that the next `send` uses that version. Used
   * after a save without an answer, and for "Show newest".
   */
  readNewest?: () => Observable<State>;

  same?: (first: State, second: State) => boolean;
}

export interface ImmediateSave<State> {
  /** What to show: the owner's latest choice, else the server's state. */
  readonly state: Signal<State>;
  readonly status: Signal<ImmediateSaveStatus>;
  readonly problem: Signal<ApiProblem | null>;
  set(state: State): void;
}

/**
 * For a switch, star or tag, which save without a button (P7.11). The change shows at once. Of
 * quick taps in a row only the last state is sent, 300 ms after it.
 *
 * The server says no: the control goes back. No answer: it stays as it was set until the look-up
 * knows; what is tapped meanwhile is sent after that. A new control for the same item, for example
 * after coming back to the page, goes on with all of that. Call in an injection context.
 */
export function createImmediateSave<State>(
  options: ImmediateSaveOptions<State>,
): ImmediateSave<State> {
  const item = inject(ImmediateSaves).itemFor(options);

  item.enter(options);
  inject(DestroyRef).onDestroy(() => item.leave(options));

  return item;
}

/** The items that are on the screen or not saved yet. */
@Injectable({ providedIn: 'root' })
class ImmediateSaves {
  private readonly pending = inject(PendingSaves);

  private readonly toasts = inject(Toasts);

  private readonly items = new Map<string, ImmediateSaveItem<unknown>>();

  itemFor<State>(options: ImmediateSaveOptions<State>): ImmediateSaveItem<State> {
    const known = this.items.get(options.id) as ImmediateSaveItem<State> | undefined;

    // The owner chose to lose what a forgotten one was waiting for.
    if (known && !known.isForgotten) {
      return known;
    }

    const item = new ImmediateSaveItem(options, this, this.pending, this.toasts);

    this.items.set(options.id, item as unknown as ImmediateSaveItem<unknown>);

    return item;
  }

  remove<State>(id: string, item: ImmediateSaveItem<State>): void {
    if (this.items.get(id) === (item as unknown)) {
      this.items.delete(id);
    }
  }
}

/** The state of one item, shared by its controls. It lives on without them until it is saved. */
class ImmediateSaveItem<State> implements ImmediateSave<State> {
  /** The newest control; after the last one left, that one. */
  private readonly options: WritableSignal<ImmediateSaveOptions<State>>;

  /** The controls on the screen. */
  private readonly controls = signal<readonly ImmediateSaveOptions<State>[]>([]);

  /** What is saved, as far as this browser knows. */
  private readonly known = linkedSignal<readonly Reading<State>[], KnownState<State>>({
    source: () => this.readControls(),
    computation: (readings, previous) => {
      const { same = Object.is } = untracked(this.options);

      return withReadings(previous?.value ?? null, readings, previous?.source ?? [], same);
    },
  });

  private readonly wanted = signal<{ state: State } | null>(null);

  private readonly currentStatus = signal<ImmediateSaveStatus>('idle');

  private readonly refusal = signal<ApiProblem | null>(null);

  private timer: ReturnType<typeof setTimeout> | undefined;

  /** From a tap until its request goes out, leaving the page would lose it. */
  private sent: (() => void) | null = null;

  /** The request whose result isn't known; one at a time, so that a slow older one can't win. */
  private sending: TrackedSave<unknown> | null = null;

  /** The version it started from: anything that isn't newer is from before it. */
  private sentVersion: number | null = null;

  readonly state = computed(() => {
    const target = this.wanted();

    return target ? target.state : this.known().state;
  });

  readonly status = this.currentStatus.asReadonly();

  readonly problem = this.refusal.asReadonly();

  constructor(
    options: ImmediateSaveOptions<State>,
    private readonly items: ImmediateSaves,
    private readonly pending: PendingSaves,
    private readonly toasts: Toasts,
  ) {
    this.options = signal(options);
  }

  get isForgotten(): boolean {
    return this.sending?.isForgotten ?? false;
  }

  enter(control: ImmediateSaveOptions<State>): void {
    this.controls.update((controls) => [...controls, control]);
    this.options.set(control);
  }

  leave(control: ImmediateSaveOptions<State>): void {
    this.controls.update((controls) => controls.filter((other) => other !== control));

    const newest = untracked(this.controls).at(-1);

    if (newest) {
      this.options.set(newest);
      return;
    }

    // Leaving the page within the 300 ms must not lose the change.
    if (this.timer !== undefined) {
      clearTimeout(this.timer);
      void this.sendWanted();
    }

    this.removeWhenOver();
  }

  set(state: State): void {
    const isChecking = this.sending !== null && untracked(this.status) === 'checking';

    this.sent ??= this.pending.announce();
    this.wanted.set({ state });
    this.refusal.set(null);
    this.currentStatus.set(isChecking ? 'checking' : 'saving');
    clearTimeout(this.timer);

    if (this.isLeft) {
      void this.sendWanted();
    } else {
      this.timer = setTimeout(() => void this.sendWanted(), SEND_AFTER_MS);
    }
  }

  private get isLeft(): boolean {
    return untracked(this.controls).length === 0;
  }

  /** After the last control left, that one still counts. */
  private readControls(): readonly Reading<State>[] {
    const controls = this.controls();
    const read = controls.length ? controls : [this.options()];

    return read.map((control) => ({
      control,
      state: control.current(),
      version: control.version?.() ?? null,
    }));
  }

  private async sendWanted(): Promise<void> {
    this.timer = undefined;

    const target = untracked(this.wanted);

    if (!target || this.sending) {
      return;
    }

    const { same = Object.is, send, version } = untracked(this.options);

    if (same(target.state, untracked(this.known).state)) {
      this.finish('idle');
      return;
    }

    const save = this.pending.start({ send: (key) => send(target.state, key) });

    this.sending = save;
    this.endAnnouncement();
    this.sentVersion = untracked(() => version?.() ?? null);

    const end = await save.send();

    if (end) {
      await this.settle(target, end, false);
      return;
    }

    this.currentStatus.set('checking');
    await this.settle(target, await save.ended, true);
  }

  private async settle(
    target: { state: State },
    end: SaveEnd<unknown>,
    wasUnanswered: boolean,
  ): Promise<void> {
    const isSaved = end.kind === 'done' || end.kind === 'removed';

    if (isSaved) {
      this.known.update(({ version }) => ({
        state: target.state,
        version: newestVersion(version, this.sentVersion),
        isOwnSave: true,
      }));
    }

    // So that the next change isn't refused because of this one.
    if (wasUnanswered) {
      await this.readNewest();
    }

    this.sending = null;

    if (untracked(this.wanted) !== target) {
      // Tapped again meanwhile: that is the state that counts.
      this.currentStatus.set('saving');

      if (this.timer === undefined) {
        void this.sendWanted();
      }
    } else if (isSaved) {
      this.finish('saved');
    } else {
      this.takeBack(target, end.problem);
    }
  }

  /** Nothing was saved, so the control goes back and says why. */
  private takeBack(target: { state: State }, refusal: ApiProblem): void {
    const { name, readNewest } = untracked(this.options);

    // The control follows the server again.
    this.finish('failed');

    if (isStale(refusal) && readNewest) {
      this.currentStatus.set('idle');
      this.toasts.error('Changed on another device', {
        action: { label: 'Show newest', run: () => this.showNewest() },
      });
      return;
    }

    this.refusal.set(refusal);

    if (this.isLeft) {
      // There is no control any more to say it.
      this.toasts.error(`${name} isn’t saved. ${refusal.detail}`, {
        action: { label: 'Try again', run: () => this.inUse().set(target.state) },
      });
    }
  }

  private async showNewest(): Promise<void> {
    const item = this.inUse();

    await item.readNewest();

    if (!item.sending && item.timer === undefined) {
      item.finish('idle');
      item.refusal.set(null);
    }
  }

  private async readNewest(): Promise<void> {
    const { readNewest, version } = untracked(this.options);

    if (!readNewest) {
      return;
    }

    try {
      const state = await firstValueFrom(withAnswerLimit(defer(readNewest)));
      const readVersion = untracked(() => version?.() ?? null);

      this.known.update((known) => ({
        ...known,
        state,
        version: newestVersion(known.version, readVersion),
      }));
    } catch {
      // What the save itself told is still right.
    }
  }

  /** For a toast that outlives this item: the page may have been opened again since then. */
  private inUse(): ImmediateSaveItem<State> {
    return this.items.itemFor(untracked(this.options));
  }

  private endAnnouncement(): void {
    this.sent?.();
    this.sent = null;
  }

  private finish(result: ImmediateSaveStatus): void {
    this.endAnnouncement();
    this.wanted.set(null);
    this.currentStatus.set(result);
    this.removeWhenOver();
  }

  /** A control that comes later starts with what the server says. */
  private removeWhenOver(): void {
    const isOver = !this.sending && this.timer === undefined;

    if (this.isLeft && (isOver || this.isForgotten)) {
      this.items.remove(untracked(this.options).id, this);
    }
  }
}
