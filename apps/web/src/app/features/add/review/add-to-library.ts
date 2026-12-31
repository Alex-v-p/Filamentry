import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { Toasts } from '../../../shared/ui/toast';
import { modelLinks } from '../../models/data/model-links';
import { importLinks } from '../data/import-links';
import { ImportsApi } from '../data/imports-api';

export interface Adding {
  importId: string;
  name: string;
  version: number;
  outcomeKey: string;
  key: string;
  /** "Add it and plan the prints": the model page opens "What to build" (D10, Q3). */
  planPrints?: boolean;
}

/**
 * "Add to library" and its "Undo" (D3). Not a part of the page: the toast lives on while the owner
 * is on the model's page.
 */
@Injectable({ providedIn: 'root' })
export class AddToLibrary {
  private readonly api = inject(ImportsApi);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  /** Rejects with an `ApiProblem` when nothing was added, or nobody knows yet. */
  async add(adding: Adding): Promise<void> {
    const { importId, name, version, outcomeKey, key } = adding;
    const added = await firstValueFrom(this.api.add(importId, version, outcomeKey, key));

    if (adding.planPrints) {
      await this.router.navigate(...modelLinks.planParts(added.model_id));
    } else {
      await this.router.navigateByUrl(importLinks.model(added.model_id));
    }

    const text = `${name} was added to your library`;

    if (added.undo_until === null) {
      this.toasts.success(text);
      return;
    }

    this.toasts.success(text, { action: { label: 'Undo', run: () => this.undo(importId, name) } });
  }

  private async undo(importId: string, name: string): Promise<void> {
    try {
      await firstValueFrom(this.api.takeBack(importId, new RequestKey().keyFor(importId)));
    } catch (error) {
      this.toasts.error(`Couldn’t undo this. ${ApiProblem.from(error).detail}`);
      return;
    }

    await this.router.navigateByUrl(importLinks.review(importId));
    this.toasts.success(`${name} is waiting to be added again`);
  }
}
