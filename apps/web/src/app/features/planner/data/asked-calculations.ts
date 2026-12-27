import { Injectable, signal } from '@angular/core';

/**
 * Calculations that a menu or a dialog of another page asked for. The planner page takes them over:
 * it follows them, opens their proposal, and says how they ended.
 */
@Injectable({ providedIn: 'root' })
export class AskedCalculations {
  private readonly waiting = signal<string | null>(null);

  /** The last one that nobody follows yet. */
  readonly next = this.waiting.asReadonly();

  ask(calculationId: string): void {
    this.waiting.set(calculationId);
  }

  take(): string | null {
    const calculationId = this.waiting();

    this.waiting.set(null);

    return calculationId;
  }
}
