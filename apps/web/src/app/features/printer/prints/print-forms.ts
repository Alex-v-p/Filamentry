/**
 * Opens the one result form from the lists and One print, and goes where its outcome leads. The
 * form says its own messages.
 */
import { Injectable, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import type { ResultFormInput } from '../../../shared/prints/result-form/result-form-types';
import { printerLinks } from '../printer-links';

@Injectable({ providedIn: 'root' })
export class PrintForms {
  private readonly forms = inject(PrintResultForms);

  private readonly router = inject(Router);

  private readonly api = inject(ApiClient);

  /** Rises when a form closed: an open page reads its prints again. */
  readonly closed = signal(0);

  async open(input: ResultFormInput, origin: HTMLElement): Promise<void> {
    const outcome = await this.forms.open(input, origin);

    this.closed.update((count) => count + 1);

    if (outcome.kind === 'not-counted') {
      await this.showPrint(outcome.printId);
    } else if (outcome.kind === 'merged') {
      await this.showPrint(outcome.printId);

      // A print that has ended is confirmed once more, as the next step of the merge.
      if (outcome.runs === 'no') {
        await this.open({ use: 'confirm', printId: outcome.printId }, origin);
      }
    } else if (outcome.kind === 'saved' && input.use === 'log') {
      await this.showWhenItMayBeTheSame(outcome.printId);
    }
  }

  private async showPrint(printId: string): Promise<void> {
    await this.router.navigateByUrl(printerLinks.print(printId));
  }

  /** A logged print that overlaps an observed one: its page asks whether they are one. */
  private async showWhenItMayBeTheSame(printId: string): Promise<void> {
    try {
      const print = await firstValueFrom(
        this.api.get('/api/v1/printer/attempts/{attempt_id}', { path: { attempt_id: printId } }),
      );

      if (print.merge_candidates.length) {
        await this.showPrint(printId);
      }
    } catch {
      // The print is saved; the lists ask the question too.
    }
  }
}
