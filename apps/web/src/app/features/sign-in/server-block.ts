import { Component, Signal, computed, inject, input } from '@angular/core';

import type { ApiProblem } from '../../core/api/problem';
import { SessionStore } from '../../core/auth/session-store';
import { Button } from '../../shared/ui/button/button';
import { Note } from '../../shared/ui/feedback/note';
import { Icon } from '../../shared/ui/icon/icon';
import { GuideLink } from '../guide/guide-link';

/**
 * Why no form can be shown: opened over http (F3.9), the server not answering (F3.10) or still
 * starting (F3.11). `waiting`: the first answer isn't in yet.
 */
export type ServerBlockKind = 'http' | 'unreachable' | 'starting' | 'waiting';

/** Call in an injection context. Null when the form can be used. */
export function injectServerBlock(): Signal<ServerBlockKind | null> {
  const session = inject(SessionStore);

  return computed(() => {
    const info = session.session();

    if (info?.insecure_transport) {
      return 'http';
    }

    const unanswered = session.unansweredSignIn();

    if (unanswered) {
      return awayKind(unanswered);
    }

    if (info) {
      return null;
    }

    const problem = session.loadError();

    return problem ? awayKind(problem) : 'waiting';
  });
}

/** The API answered that it isn't ready; a proxy without an API behind it doesn't answer so. */
export function awayKind(problem: ApiProblem): 'starting' | 'unreachable' {
  return problem.kind === 'problem' && problem.status === 503 ? 'starting' : 'unreachable';
}

@Component({
  selector: 'app-server-block',
  imports: [Button, GuideLink, Icon, Note],
  host: { class: 'col g16' },
  template: `
    @switch (kind()) {
      @case ('http') {
        <app-note
          kind="warn"
          icon="lock"
          heading="Use the secure address"
          body="You opened Filamentry with http. Your sign-in can’t be kept safely this way, so signing in is off."
        />

        @if (secureAddress(); as address) {
          <a class="btn pri" [href]="address">Open the https address</a>
        }

        <app-guide-link class="col" section="https" look="button"
          >How to set this up</app-guide-link
        >
      }

      @case ('unreachable') {
        <app-note
          kind="bad"
          icon="nolink"
          heading="Filamentry isn’t answering"
          body="Your library is safe. Check that the server is on, and that this device is on your home network or VPN."
        />

        <button appButton type="button" (click)="retry()">
          <app-icon name="reset" />

          Try again
        </button>

        <p class="s m">Trying by itself every 10 s.</p>
      }

      @case ('starting') {
        <div class="panel row g12 p-4" role="status">
          <span class="spin" aria-hidden="true"></span>

          <p>
            <b>Filamentry is starting.</b>
            <span class="m">This can take a minute after an update.</span>
          </p>
        </div>
      }
    }
  `,
})
export class ServerBlock {
  readonly kind = input.required<ServerBlockKind>();

  private readonly session = inject(SessionStore);

  /** The same page with https. Only the address the server gives is used, never a guess. */
  protected readonly secureAddress = computed(() => {
    const origin = this.session.session()?.https_address;

    return origin ? `${origin}${location.pathname}${location.search}` : null;
  });

  protected retry(): void {
    void this.session.load();
  }
}
