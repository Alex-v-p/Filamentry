import { Injectable } from '@angular/core';

import type { RulesValues } from './rules-values';

/** What was typed but not saved, while the owner compares night rules (D5: "changes kept"). */
@Injectable({ providedIn: 'root' })
export class KeptRules {
  private changes: Partial<RulesValues> = {};

  keep(changes: Partial<RulesValues>): void {
    this.changes = changes;
  }

  /** Once: afterwards the form holds them. */
  take(): Partial<RulesValues> {
    const changes = this.changes;

    this.changes = {};

    return changes;
  }
}
