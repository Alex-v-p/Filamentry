/** The source links under the files (M29, M2.8). Stored only: the app never requests them. */
import { Component, computed, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Clipboard } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { formatWhen } from '../../../shared/ui/numbers';
import { Toasts } from '../../../shared/ui/toast';
import { ModelSaves } from '../data/model-saves';
import { ModelStore } from '../data/model-store';
import type { SourceView } from '../data/model-types';
import { openLinkDialog } from './link-dialog';
import { isWebAddress } from './link-rules';

@Component({
  selector: 'app-source-links',
  imports: [Button, Icon],
  template: `
    <ul class="col g8">
      @for (row of rows(); track row.link.id) {
        <li class="flex items-start gap-2">
          <app-icon class="mt-3" name="link" />

          <div class="min-w-0 grow py-2 [overflow-wrap:anywhere]">
            @if (row.isOpenable) {
              <a class="link" target="_blank" rel="noreferrer noopener" [href]="row.link.url">{{
                row.link.url
              }}</a>
            } @else {
              <span>{{ row.link.url }}</span>
            }

            @if (row.note) {
              <p class="s m">{{ row.note }}</p>
            }
          </div>

          <button
            appButton
            icon
            aria-haspopup="menu"
            aria-label="More for this link"
            (click)="openLinkMenu(row.link, $event.currentTarget)"
          >
            <app-icon name="more" />
          </button>
        </li>
      }
    </ul>

    <button
      appButton
      small
      class="mt-2"
      [unavailable]="connection.isOffline()"
      (click)="add($event.currentTarget)"
    >
      Add link
    </button>
  `,
})
export class SourceLinks {
  protected readonly connection = inject(Connection);

  private readonly store = inject(ModelStore);

  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly surfaces = inject(Surfaces);

  private readonly clipboard = inject(Clipboard);

  private readonly toasts = inject(Toasts);

  private readonly reload = () => this.store.reload();

  protected readonly rows = computed(() => {
    const now = Date.now();

    return (this.store.data()?.model.links ?? []).map((link) => {
      const stopped = formatWhen(link.not_working_since, now)?.text;
      const notes = [
        link.version_text ? `Version ${link.version_text}` : null,
        stopped ? `No longer works, noted ${stopped}` : null,
      ];

      return {
        link,
        isOpenable: isWebAddress(link.url),
        note: notes.filter(Boolean).join(', '),
      };
    });
  });

  protected add(origin: EventTarget | null): void {
    openLinkDialog(this.surfaces, { store: this.store, link: null }, origin as HTMLElement);
  }

  protected openLinkMenu(link: SourceView, origin: EventTarget | null): void {
    openMenu(this.surfaces, {
      title: 'More for this link',
      origin: origin as HTMLElement,
      entries: this.entries(link, origin as HTMLElement),
    });
  }

  private entries(link: SourceView, origin: HTMLElement): MenuEntry[] {
    const offline = this.connection.isOffline() ? 'No connection.' : undefined;
    const isBroken = link.not_working_since !== null;

    return [
      { text: 'Copy link', run: () => void this.copy(link) },
      {
        text: 'Change link or version',
        unavailable: offline,
        run: () => openLinkDialog(this.surfaces, { store: this.store, link }, origin),
      },
      {
        text: isBroken ? 'It works again' : 'Mark as no longer working',
        unavailable: offline,
        run: () => this.mark(link, isBroken, origin),
      },
      { text: 'Remove link', unavailable: offline, run: () => this.remove(link, origin) },
    ];
  }

  private async copy(link: SourceView): Promise<void> {
    if (await this.clipboard.write(link.url)) {
      this.toasts.success('Link copied');
    }
  }

  private showLinks(change: (links: readonly SourceView[]) => SourceView[]): void {
    this.store.changeModel({ links: change(this.store.data()?.model.links ?? []) });
  }

  private mark(link: SourceView, isWorking: boolean, about: HTMLElement): void {
    void this.saves.run(
      {
        doing: 'marking the link',
        notDone: 'Couldn’t mark the link.',
        about,
        show: () =>
          this.showLinks((links) =>
            links.map((one) =>
              one.id === link.id
                ? { ...one, not_working_since: isWorking ? null : new Date().toISOString() }
                : one,
            ),
          ),
        done: isWorking ? 'Marked as working' : 'Marked as no longer working',
        send: (idempotencyKey) =>
          this.api.put('/api/v1/library/sources/{source_id}/working', {
            path: { source_id: link.id },
            body: { is_working: isWorking },
            idempotencyKey,
          }),
      },
      this.reload,
    );
  }

  private remove(link: SourceView, about: HTMLElement): void {
    void this.saves.run(
      {
        doing: 'removing the link',
        notDone: 'Couldn’t remove the link.',
        about,
        show: () => this.showLinks((links) => links.filter((one) => one.id !== link.id)),
        done: 'Link removed',
        send: (idempotencyKey) =>
          this.api.delete('/api/v1/library/sources/{source_id}', {
            path: { source_id: link.id },
            idempotencyKey,
          }),
      },
      this.reload,
    );
  }
}
