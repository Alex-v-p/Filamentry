import { Component, computed, inject } from '@angular/core';

import { ApiProblem } from '../../../core/api/problem';
import { SessionStore } from '../../../core/auth/session-store';
import { Clock } from '../../../core/format/clock';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { Connection } from '../../../core/shell/connection';
import { SignOut } from '../../../core/shell/sign-out';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import { Surfaces, UnsavedChanges } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { GuideLink } from '../../guide/guide-link';
import { ask } from '../ask-dialog';
import { SectionTitle } from '../section-title';
import { SettingRow } from '../setting-row';
import { PasswordDialog } from './password-dialog';
import { momentWords } from './when-words';

/** The password and the sessions of the owner (F22, F23.2 and F23.4 to F23.8). */
@Component({
  selector: 'app-password-section',
  imports: [Button, GuideLink, Note, SectionTitle, SettingRow],
  host: { class: 'col g8' },
  template: `
    <h2 class="t2" appSectionTitle="password">Password</h2>

    @if (session.session()?.auth_enabled === false) {
      <app-note
        kind="warn"
        icon="lock"
        heading="Sign-in is turned off"
        body="Everyone who can open this address can see and change everything. You turn it on at installation."
      />

      <app-guide-link class="self-start" section="sign-in" look="small">
        How to turn it on
      </app-guide-link>
    } @else {
      <app-setting-row title="Change your password" text="This signs out your other devices.">
        <button appButton [unavailable]="connection.isOffline()" (click)="change($event)">
          Change
        </button>
      </app-setting-row>

      <app-setting-row title="This device" [text]="since()">
        <button appButton [unavailable]="connection.isOffline()" (click)="signingOut.run()">
          Sign out
        </button>
      </app-setting-row>

      @if (devices() !== null) {
        <app-setting-row
          title="All devices"
          [text]="
            devices() === 1
              ? 'Only this device is signed in.'
              : devices() + ' devices are signed in.'
          "
          stacks
        >
          @if (devices()! > 1) {
            <button
              appButton
              class="self-start"
              [unavailable]="connection.isOffline()"
              (click)="signOutEverywhere()"
            >
              Sign out everywhere
            </button>
          }
        </app-setting-row>
      }
    }
  `,
})
export class PasswordSection {
  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly unsaved = inject(UnsavedChanges);

  private readonly pending = inject(PendingSaves);

  private readonly clock = inject(Clock);

  protected readonly session = inject(SessionStore);

  protected readonly connection = inject(Connection);

  protected readonly signingOut = inject(SignOut);

  protected readonly since = computed(() => {
    const since = this.session.session()?.signed_in_since;

    return since ? `Signed in since ${momentWords(since, this.clock.now(), ', ')}.` : '';
  });

  /** This one and the others; null while the server hasn't said. */
  protected readonly devices = computed(() => {
    const others = this.session.session()?.other_sessions;

    return others === null || others === undefined ? null : others + 1;
  });

  constructor() {
    // Another device may have signed in or out since the app was opened.
    void this.session.load();
  }

  protected change(event: Event): void {
    this.surfaces.open(PasswordDialog, {
      kind: 'dialog',
      title: 'Change your password',
      origin: event.currentTarget as HTMLElement,
    });
  }

  protected async signOutEverywhere(): Promise<void> {
    const agreed = await ask(this.surfaces, {
      title: 'Sign out on all devices?',
      paragraphs: [
        `That’s ${this.devices()} devices, including this one. You need your password to come back.`,
      ],
      stay: 'Cancel',
      go: 'Sign out everywhere',
    });

    if (!agreed) {
      return;
    }

    try {
      await this.session.signOutEverywhere();
    } catch (error) {
      this.report(ApiProblem.from(error));
      return;
    }

    this.unsaved.discardAll();
    this.pending.discardAll();
  }

  private report(problem: ApiProblem): void {
    const isRefusal = problem.kind === 'problem' && problem.status < 500;
    const options = {
      action: { label: 'Try again', run: () => void this.signOutEverywhere() },
    };

    if (isRefusal) {
      this.toasts.error('Couldn’t sign out. You’re still signed in.', options);
    } else {
      this.toasts.noAnswer('No answer. You may still be signed in.', options);
    }
  }
}
