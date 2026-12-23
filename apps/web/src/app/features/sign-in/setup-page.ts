/**
 * TEMPORARY: the first-setup design (D9) is not approved yet. A plain page from the existing
 * controls so that the app can be used; D9 replaces it.
 */
import { Component, inject, signal } from '@angular/core';
import { Title } from '@angular/platform-browser';
import { Router } from '@angular/router';

import { ApiProblem } from '../../core/api/problem';
import { SessionStore } from '../../core/auth/session-store';
import { Button } from '../../shared/ui/button/button';

@Component({
  selector: 'app-setup-page',
  imports: [Button],
  templateUrl: './setup-page.html',
  host: { class: 'mx-auto block max-w-md px-4 py-16' },
})
export class SetupPage {
  private readonly session = inject(SessionStore);

  private readonly router = inject(Router);

  protected readonly error = signal<string | null>(null);

  protected readonly busy = signal(false);

  constructor() {
    inject(Title).setTitle('Set up, Filamentry');
  }

  protected async setUp(event: Event, code: string, password: string): Promise<void> {
    event.preventDefault();

    if (this.busy()) {
      return;
    }

    this.busy.set(true);
    this.error.set(null);

    try {
      await this.session.setup(code.trim(), password);
      await this.router.navigateByUrl('/');
    } catch (error) {
      this.error.set(ApiProblem.from(error).detail);
    }

    this.busy.set(false);
  }
}
