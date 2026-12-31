/** `/printer/log`: the form of a new print over "Prints to confirm" (D6, "Screens"). */
import { Component, ElementRef, afterNextRender, inject } from '@angular/core';
import { Router } from '@angular/router';

import { ConfirmList } from '../confirm/confirm-list';
import { printerLinks } from '../printer-links';
import { PrintForms } from '../prints/print-forms';

@Component({
  selector: 'app-log-page',
  imports: [ConfirmList],
  template: '<app-confirm-list />',
})
export class LogPage {
  private readonly router = inject(Router);

  private readonly forms = inject(PrintForms);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  constructor() {
    afterNextRender(() => void this.openForm());
  }

  private async openForm(): Promise<void> {
    const origin = this.element.querySelector<HTMLElement>('h1') ?? this.element;

    await this.forms.open({ use: 'log' }, origin);

    if (this.router.url.startsWith(printerLinks.log)) {
      await this.router.navigateByUrl(printerLinks.confirm, { replaceUrl: true });
    }
  }
}
