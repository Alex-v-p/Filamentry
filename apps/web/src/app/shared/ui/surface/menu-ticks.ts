import { signal } from '@angular/core';

import { MenuStep, MenuTick } from './menu-types';

/** Quick taps in a row: only the last state is sent. */
const SEND_AFTER_MS = 300;

/** Shows a tick right away, saves it a moment later and takes it back when that fails. */
export class MenuTicks {
  /** What the owner sees, for rows that are not saved yet. */
  private readonly shown = signal<ReadonlyMap<string, boolean>>(new Map());

  /** Saved from here; the list itself may still have the state from before. */
  private readonly saved = new Map<string, boolean>();

  private readonly errors = signal<ReadonlyMap<string, string>>(new Map());

  private readonly timers = new Map<string, ReturnType<typeof setTimeout>>();

  private readonly sending = new Set<string>();

  constructor(private readonly step: MenuStep) {}

  isChecked(tick: MenuTick): boolean {
    return this.shown().get(tick.id) ?? this.savedState(tick);
  }

  errorOf(tick: MenuTick): string | null {
    return this.errors().get(tick.id) ?? null;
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

  /** The menu closes: what is still waiting goes out now. */
  flush(): void {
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
      return;
    }

    this.sending.add(id);

    let hasFailed = false;

    try {
      await this.step.save(id, checked);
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
      this.errors.update((errors) => new Map(errors).set(id, this.step.failed(tick, checked)));
      this.shown.update((shown) => without(shown, id));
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
