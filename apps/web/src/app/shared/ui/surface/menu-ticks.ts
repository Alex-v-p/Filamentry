import { signal } from '@angular/core';

import { answerInTime } from './answer-in-time';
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
}

/** Steps that are open or still saving: opening one again goes on with what is under way. */
const inUse = new WeakMap<MenuTickStep, MenuTicks>();

/** Call `leave` when the step is no longer in view. */
export function enterTicks(step: MenuTickStep, reportLateFailure: ReportLateFailure): MenuTicks {
  const ticks = ticksInUse(step, reportLateFailure);

  ticks.enter();

  return ticks;
}

function ticksInUse(step: MenuTickStep, reportLateFailure: ReportLateFailure): MenuTicks {
  const ticks = inUse.get(step) ?? new MenuTicks(step, reportLateFailure);

  inUse.set(step, ticks);

  return ticks;
}

/** Shows a tick right away, saves it a moment later and takes it back when that fails. */
export class MenuTicks {
  /** What the owner sees, for rows that are not saved yet. */
  private readonly shown = signal<ReadonlyMap<string, boolean>>(new Map());

  /** Saved from here; the list itself may still have the state from before. */
  private readonly saved = new Map<string, boolean>();

  private readonly errors = signal<ReadonlyMap<string, string>>(new Map());

  private readonly timers = new Map<string, ReturnType<typeof setTimeout>>();

  private readonly sending = new Set<string>();

  private isInView = false;

  private failedLate: FailedTick[] = [];

  constructor(
    readonly step: MenuTickStep,
    private readonly reportLateFailure: ReportLateFailure,
  ) {}

  isChecked(tick: MenuTick): boolean {
    return this.shown().get(tick.id) ?? this.savedState(tick);
  }

  errorOf(tick: MenuTick): string | null {
    return this.errors().get(tick.id) ?? null;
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
      this.shown.update((shown) => without(shown, id));
      this.finishWhenLeft();
      return;
    }

    this.sending.add(id);

    let hasFailed = false;

    try {
      await answerInTime(this.step.save(id, checked));
      this.saved.set(id, checked);
    } catch {
      hasFailed = true;
    }

    this.sending.delete(id);

    if (this.timers.has(id)) {
      // Tapped again meanwhile: that is the state that counts.
      await this.send(id);
      return;
    }

    if (hasFailed) {
      this.takeBack({ tick, checked });
    }

    this.finishWhenLeft();
  }

  private takeBack(failed: FailedTick): void {
    const { tick, checked } = failed;

    this.errors.update((errors) => new Map(errors).set(tick.id, this.step.failed(tick, checked)));
    this.shown.update((shown) => without(shown, tick.id));

    if (!this.isInView) {
      this.failedLate.push(failed);
    }
  }

  /** One toast at a time, so everything that failed is reported together, once all is answered. */
  private finishWhenLeft(): void {
    if (this.isInView || this.sending.size || this.timers.size) {
      return;
    }

    inUse.delete(this.step);

    const failed = this.failedLate;

    this.failedLate = [];

    if (failed.length) {
      this.reportLateFailure({
        text: failed.map(({ tick, checked }) => this.step.failed(tick, checked)).join(' '),
        tryAgain: () => this.tryAgain(failed),
      });
    }
  }

  private tryAgain(failed: readonly FailedTick[]): void {
    // The step may have been opened again meanwhile.
    const ticks = ticksInUse(this.step, this.reportLateFailure);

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
