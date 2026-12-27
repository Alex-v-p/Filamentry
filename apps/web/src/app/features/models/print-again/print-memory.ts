/** Keeps the drawer's choices while another form (weigh, add a spool, confirm) takes its place. */
import { Injectable } from '@angular/core';

import type { Choices } from './print-choices';

/** The figures that were on screen when the owner started typing. */
export interface TypedAgainst {
  revision: string;

  basis: string;
}

export interface Kept {
  choices: Choices;

  started: Choices;

  typedAgainst: TypedAgainst | null;
}

@Injectable({ providedIn: 'root' })
export class PrintMemory {
  private readonly kept = new Map<string, Kept>();

  keep(modelId: string, value: Kept): void {
    this.kept.set(modelId, value);
  }

  /** Only once: a drawer that is opened later starts anew. */
  take(modelId: string): Kept | null {
    const value = this.kept.get(modelId) ?? null;

    this.kept.delete(modelId);

    return value;
  }
}
