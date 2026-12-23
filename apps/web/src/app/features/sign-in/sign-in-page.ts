/**
 * TEMPORARY: the sign-in design (D9) is not approved yet. A plain page from the existing
 * controls so that the app can be used; D9 replaces it. Board P10.9 (http) is from D0 and stays.
 */
import { DOCUMENT } from '@angular/common';
import { Component, computed, inject, input, signal } from '@angular/core';
import { Title } from '@angular/platform-browser';
import { Router } from '@angular/router';

import { ApiProblem } from '../../core/api/problem';
import { safeReturnUrl } from '../../core/auth/return-url';
import { SessionStore } from '../../core/auth/session-store';
import { PageProblem } from '../../core/shell/page-problem';
import { transportOf } from '../../core/shell/privacy';

@Component({
  selector: 'app-sign-in-page',
  imports: [PageProblem],
  templateUrl: './sign-in-page.html',
  host: { class: 'mx-auto block max-w-md px-4 py-16' },
})
export class SignInPage {
  /** From the address: where to go after signing in. */
  readonly returnTo = input<string>();

  private readonly session = inject(SessionStore);

  private readonly router = inject(Router);

  private readonly document = inject(DOCUMENT);

  protected readonly error = signal<string | null>(null);

  protected readonly busy = signal(false);

  protected readonly cannotWorkHere = computed(
    () => !!transportOf(this.session.session()).insecure_transport,
  );

  constructor() {
    inject(Title).setTitle('Sign in, Filamentry');
  }

  protected async signIn(event: Event, password: string): Promise<void> {
    event.preventDefault();

    if (this.busy()) {
      return;
    }

    this.busy.set(true);
    this.error.set(null);

    try {
      await this.session.signIn(password);
      await this.router.navigateByUrl(safeReturnUrl(this.returnTo()));
    } catch (error) {
      this.error.set(ApiProblem.from(error).detail);
    }

    this.busy.set(false);
  }

  protected openSecureAddress(): void {
    const location = this.document.location;

    // ASSUMPTION(https-address): the same host name, on the usual https port.
    location.assign(`https://${location.hostname}${location.pathname}${location.search}`);
  }
}
