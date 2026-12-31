import { Component, DestroyRef, computed, effect, inject, signal } from '@angular/core';

import { SessionStore } from '../../../core/auth/session-store';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { ItemRef, itemKey, typedAsText } from '../../../core/saves/typed-text';
import { Button } from '../button/button';
import { Clipboard } from '../feedback/clipboard';
import { injectSurface } from '../surface/open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther } from '../surface/surface-frame';

export interface GoneItemData {
  item: ItemRef;

  /** Told while the dialog is on the screen. */
  showing: (isShowing: boolean) => void;
}

/** What was typed for a record that was deleted meanwhile, in place of its form. */
@Component({
  selector: 'app-gone-item',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame hasCross>
      <p>
        It was deleted, so your changes can’t be saved.

        @if (hasText()) {
          What you typed is still here.
        }
      </p>

      <dl class="flex flex-col gap-3 select-text">
        @for (field of fields(); track $index) {
          <div>
            <dt class="s m">{{ field.label }}</dt>

            <dd class="wrap-anywhere whitespace-pre-wrap">{{ field.text }}</dd>
          </div>
        }
      </dl>

      <p class="s" role="status">{{ copyResult() }}</p>

      @if (hasText()) {
        <button appButton surfaceOther (click)="discard()">Discard</button>
      }

      @if (hasText()) {
        <button appButton surfaceMain kind="primary" data-surface-focus (click)="copy()">
          Copy my text
        </button>
      } @else {
        <button appButton surfaceMain kind="primary" data-surface-focus (click)="discard()">
          Close
        </button>
      }
    </app-surface-frame>
  `,
})
export class GoneItemDialog {
  private readonly surface = injectSurface<GoneItemData, void>();

  private readonly pending = inject(PendingSaves);

  private readonly session = inject(SessionStore);

  private readonly clipboard = inject(Clipboard);

  /** More than one form of the same record can be unsaved. */
  private readonly things = computed(() => {
    const key = itemKey(this.surface.data.item);

    return this.pending.unsaved().filter(({ item }) => item && itemKey(item) === key);
  });

  protected readonly fields = computed(() => this.things().flatMap(({ changes }) => changes ?? []));

  /** Nothing to tell or copy when only a secret changed, or a file that a reload lost. */
  protected readonly hasText = computed(() => this.fields().length > 0);

  protected readonly copyResult = signal('');

  constructor() {
    const { showing } = this.surface.data;

    showing(true);
    inject(DestroyRef).onDestroy(() => showing(false));

    // With nothing to copy there is nothing to come back for: every way out ends it like Discard.
    this.surface.guardClose((reason) => {
      if (reason !== 'replaced' && !this.hasText()) {
        this.pending.discardUnsaved(this.things());
      }

      return true;
    });

    let wasSignedIn = false;

    // The session ended, or nothing is left: the typed text may not stay on the screen. A page
    // that needs no sign-in, such as a pattern page, can open it without a session.
    effect(() => {
      const isSignedIn = this.session.state() === 'signed_in';
      const hasEnded = wasSignedIn && !isSignedIn;

      wasSignedIn ||= isSignedIn;

      if (hasEnded || this.things().length === 0) {
        this.surface.close();
      }
    });
  }

  protected async copy(): Promise<void> {
    const isCopied = await this.clipboard.write(typedAsText(this.fields()));

    this.copyResult.set(
      isCopied ? 'Copied' : 'Couldn’t copy. Select the text and copy it yourself.',
    );
  }

  protected discard(): void {
    this.pending.discardUnsaved(this.things());
    this.surface.close();
  }
}
