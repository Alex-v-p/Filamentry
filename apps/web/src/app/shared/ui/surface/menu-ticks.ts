import { signal } from '@angular/core';
import { from } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveEnd } from '../../../core/saves/tracked-save';
import { MenuTick, MenuTickStep } from './menu-types';

/** Quick taps in a row: only the last state is sent. */
const SEND_AFTER_MS = 300;

/** What didn't save after the step was left, when there is no row any more to say so. */
export interface LateFailure {
  text: string;
  tryAgain: () => void;
}

type ReportLateFailure = (failure: LateFailure) => void;

interface FailedTick {
  tick: MenuTick;
  checked: boolean;
  problem: ApiProblem;
}

/** Steps that are open or still saving: opening one again goes on with what is under way. */
const inUse = new WeakMap<MenuTickStep, MenuTicks>();

/** Call `leave` when the step is no longer in view. */
export function enterTicks(
  step: MenuTickStep,
  pending: PendingSaves,
  reportLateFailure: ReportLateFailure,
): MenuTicks {
  const ticks = ticksInUse(step, pending, reportLateFailure);

  ticks.enter();

  return ticks;
}

function ticksInUse(
  step: MenuTickStep,
  pending: PendingSaves,
  reportLateFailure: ReportLateFailure,
): MenuTicks {
  const ticks = inUse.get(step) ?? new MenuTicks(step, pending, reportLateFailure);

  inUse.set(step, ticks);

  return ticks;
}

/**
 * Shows a tick right away, saves it a moment later and takes it back when the server says no. Without
 * an answer it stays as it is until the look-up knows; what is tapped meanwhile is sent after that.
 */
export class MenuTicks {
  /** What the owner sees, for rows that are not saved yet. */
  private readonly shown = signal<ReadonlyMap<string, boolean>>(new Map());

  /** Saved from here; the list itself may still have the state from before. */
  private readonly saved = new Map<string, boolean>();

  private readonly errors = signal<ReadonlyMap<string, string>>(new Map());

  private readonly timers = new Map<string, ReturnType<typeof setTimeout>>();

  /** From a tap until its request goes out, leaving the page would lose it. */
  private readonly announced = new Map<string, () => void>();

  /** Rows with a request whose result isn't known; one at a time per row. */
  private readonly sending = new Set<string>();

  /** Those of them that got no answer. */
  private readonly unanswered = signal<ReadonlySet<string>>(new Set());

  private isInView = false;

  private failedLate: FailedTick[] = [];

  constructor(
    readonly step: MenuTickStep,
    private readonly pending: PendingSaves,
    private readonly reportLateFailure: ReportLateFailure,
  ) {}

  isChecked(tick: MenuTick): boolean {
    return this.shown().get(tick.id) ?? this.savedState(tick);
  }

  errorOf(tick: MenuTick): string | null {
    return this.errors().get(tick.id) ?? null;
  }

  /** "No answer. Checking what is saved." */
  isChecking(tick: MenuTick): boolean {
    return this.unanswered().has(tick.id);
  }

  enter(): void {
    this.isInView = true;
    // The rows say it now.
    this.failedLate = [];
  }

  /** What is still waiting goes out now. */
  leave(): void {
    this.isInView = false;
    this.sendWaiting();
    this.finishWhenLeft();
  }

  change(tick: MenuTick, checked: boolean): void {
    this.errors.update((errors) => without(errors, tick.id));
    this.shown.update((shown) => new Map(shown).set(tick.id, checked));

    if (!this.announced.has(tick.id)) {
      this.announced.set(tick.id, this.pending.announce());
    }

    clearTimeout(this.timers.get(tick.id));
    this.timers.set(
      tick.id,
      setTimeout(() => void this.send(tick.id), SEND_AFTER_MS),
    );
  }

  private sendWaiting(): void {
    [...this.timers.keys()].forEach((id) => void this.send(id));
  }

  private async send(id: string): Promise<void> {
    clearTimeout(this.timers.get(id));

    if (this.sending.has(id)) {
      // Sent by the answer that is still on its way.
      return;
    }

    this.timers.delete(id);

    const checked = this.shown().get(id);
    const tick = this.find(id);

    if (!tick || checked === undefined || checked === this.savedState(tick)) {
      this.endAnnouncement(id);
      this.shown.update((shown) => without(shown, id));
      this.finishWhenLeft();
      return;
    }

    this.sending.add(id);

    const end = await this.save(id, checked);
    const isSaved = end.kind === 'done' || end.kind === 'removed';

    this.sending.delete(id);

    if (isSaved) {
      this.saved.set(id, checked);
    }

    if (this.timers.has(id)) {
      // Tapped again meanwhile: that is the state that counts.
      await this.send(id);
      return;
    }

    if (!isSaved) {
      this.takeBack({ tick, checked, problem: end.problem });
    }

    this.finishWhenLeft();
  }

  /** Settles when the result is known, however long that takes. */
  private async save(id: string, checked: boolean): Promise<SaveEnd<unknown>> {
    const save = this.pending.start({ send: (key) => from(this.step.save(id, checked, key)) });

    this.endAnnouncement(id);

    const end = await save.send();

    if (end) {
      return end;
    }

    this.unanswered.update((ids) => new Set(ids).add(id));
    // What the others did can be told already.
    this.finishWhenLeft();

    const later = await save.ended;

    this.unanswered.update((ids) => new Set([...ids].filter((other) => other !== id)));

    return later;
  }

  private endAnnouncement(id: string): void {
    this.announced.get(id)?.();
    this.announced.delete(id);
  }

  private takeBack(failed: FailedTick): void {
    const { tick } = failed;

    this.errors.update((errors) => new Map(errors).set(tick.id, this.failureText(failed)));
    this.shown.update((shown) => without(shown, tick.id));

    if (!this.isInView) {
      this.failedLate.push(failed);
    }
  }

  private failureText({ tick, checked, problem }: FailedTick): string {
    return `${this.step.failed(tick, checked)} ${problem.detail}`;
  }

  /**
   * One toast at a time, so everything that failed is reported together. A row without an answer
   * can take long, so it comes in a toast of its own.
   */
  private finishWhenLeft(): void {
    const isAnswerComing = [...this.sending].some((id) => !this.unanswered().has(id));
    const isTapWaiting = [...this.timers.keys()].some((id) => !this.sending.has(id));

    if (this.isInView || isAnswerComing || isTapWaiting) {
      return;
    }

    if (this.sending.size === 0) {
      inUse.delete(this.step);
    }

    const failed = this.failedLate;

    this.failedLate = [];

    if (failed.length) {
      this.reportLateFailure({
        text: failed.map((tick) => this.failureText(tick)).join(' '),
        tryAgain: () => this.tryAgain(failed),
      });
    }
  }

  private tryAgain(failed: readonly FailedTick[]): void {
    // The step may have been opened again meanwhile.
    const ticks = ticksInUse(this.step, this.pending, this.reportLateFailure);

    failed.forEach(({ tick, checked }) => ticks.change(tick, checked));

    if (!ticks.isInView) {
      ticks.sendWaiting();
    }
  }

  private savedState(tick: MenuTick): boolean {
    return this.saved.get(tick.id) ?? tick.checked;
  }

  private find(id: string): MenuTick | undefined {
    return this.step.ticks().find((tick) => tick.id === id);
  }
}

function without<Value>(map: ReadonlyMap<string, Value>, id: string): ReadonlyMap<string, Value> {
  return new Map([...map].filter(([key]) => key !== id));
}
