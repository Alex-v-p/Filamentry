/** `/printer/confirm`, and with a print its form over the list (D6, "Screens"). */
import { Component, afterNextRender, inject, ElementRef } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { printerLinks } from '../printer-links';
import { PrintForms } from '../prints/print-forms';
import { ConfirmList } from './confirm-list';

@Component({
  selector: 'app-confirm-page',
  imports: [ConfirmList],
  template: '<app-confirm-list />',
})
export class ConfirmPage {
  private readonly route = inject(ActivatedRoute);

  private readonly router = inject(Router);

  private readonly api = inject(ApiClient);

  private readonly forms = inject(PrintForms);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  constructor() {
    const printId = this.route.snapshot.paramMap.get('printId');

    if (printId) {
      afterNextRender(() => void this.openFormOf(printId));
    }
  }

  private async openFormOf(printId: string): Promise<void> {
    const path = { attempt_id: printId };

    try {
      const print = await firstValueFrom(
        this.api.get('/api/v1/printer/attempts/{attempt_id}', { path }),
      );

      // A running print has no form: its page is the place.
      if (print.state === 'running' && print.origin === 'observed') {
        await this.router.navigateByUrl(printerLinks.print(print.id), { replaceUrl: true });

        return;
      }
    } catch {
      // The form says what didn't load.
    }

    const origin = this.element.querySelector<HTMLElement>('h1') ?? this.element;

    await this.forms.open({ use: 'confirm', printId }, origin);

    // The address of the form goes with it, unless the outcome led somewhere else.
    if (this.router.url.startsWith(printerLinks.confirmPrint(printId))) {
      await this.router.navigateByUrl(printerLinks.confirm, { replaceUrl: true });
    }
  }
}
