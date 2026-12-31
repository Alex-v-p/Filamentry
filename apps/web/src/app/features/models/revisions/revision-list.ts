/** The revisions of the model, the one in use first (M1, M19). */
import { Component, computed, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { ADD_FILES_IS_BUILT, openAddFiles } from '../files/open-add-files';
import { ADD_REVISION_IS_BUILT } from '../adding/open-add-revision';
import { modelLinks } from '../data/model-links';
import { ModelStore } from '../data/model-store';
import type { Revision } from '../data/model-types';
import { DELETE_REASONS, REVISION_STATUS } from '../data/model-words';
import { RevisionActions } from './revision-actions';
import {
  FOLDED_FROM,
  RevisionFilter,
  revisionLine,
  revisionNote,
  shownRevisions,
} from './revision-words';

const NO_CONNECTION = 'No connection.';

@Component({
  selector: 'app-revision-list',
  imports: [Button, Icon, RouterLink, Status],
  providers: [RevisionActions],
  templateUrl: './revision-list.html',
})
export class RevisionList {
  protected readonly store = inject(ModelStore);

  private readonly actions = inject(RevisionActions);

  private readonly connection = inject(Connection);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  protected readonly filter = signal<RevisionFilter>('all');

  protected readonly isOpen = signal(false);

  protected readonly revisions = computed(() => this.store.data()?.revisions ?? []);

  protected readonly isFoldable = computed(() => this.revisions().length >= FOLDED_FROM);

  protected readonly fittingCount = computed(
    () => this.revisions().filter((one) => one.status === 'fits').length,
  );

  /** Only with several parts: whose revision it is. */
  private readonly partNames = computed(() => {
    const parts = this.store.data()?.parts ? (this.store.detail.data()?.parts ?? []) : [];

    return new Map(
      parts.flatMap((part) => part.revisions.map((one) => [one.id, part.name] as const)),
    );
  });

  protected readonly rows = computed(() => {
    const now = Date.now();
    const { shown, hidden } = shownRevisions(this.revisions(), this.filter(), this.isOpen());

    return {
      hidden,
      cards: shown.map((revision) => ({
        revision,
        part: this.partNames().get(revision.id) ?? null,
        note: revisionNote(revision),
        line: revisionLine(revision, now),
        status: REVISION_STATUS[revision.status],
      })),
    };
  });

  protected readonly compareLink = computed(() =>
    this.revisions().length > 1 ? modelLinks.compare(this.store.modelId()!) : null,
  );

  protected show(revisionId: string): void {
    const commands = [modelLinks.model(this.store.modelId()!)];

    void this.router.navigate(commands, { queryParams: { rev: revisionId } });
  }

  protected openRevisionMenu(revision: Revision, origin: EventTarget | null): void {
    openMenu(this.surfaces, {
      title: `More for revision ${revision.label}`,
      origin: origin as HTMLElement,
      entries: this.entries(revision, origin as HTMLElement),
    });
  }

  private entries(revision: Revision, origin: HTMLElement): MenuEntry[] {
    const data = this.store.data()!;
    const modelId = data.model.id;
    const offline = this.connection.isOffline() ? NO_CONNECTION : undefined;
    const inUse = data.revisions.find((one) => one.is_in_use);
    const other = revision.is_in_use ? data.revisions.find((one) => !one.is_in_use) : inUse;
    const entries: MenuEntry[] = [
      { text: 'Show this revision', run: () => this.show(revision.id) },
    ];

    if (!revision.is_in_use && !data.parts) {
      entries.push({
        text: 'Use this revision',
        unavailable: offline,
        run: () => void this.actions.use(revision, origin),
      });
    }

    entries.push({
      text: 'Did it fit?',
      unavailable: offline,
      link: modelLinks.fit(modelId, revision.id),
    });

    if (other) {
      entries.push({
        text: `Compare with revision ${other.label}`,
        run: () => this.compare(revision, other),
      });
    }

    entries.push({
      text: 'Change name and note',
      unavailable: offline,
      run: () => this.actions.rename(revision, origin),
    });

    if (ADD_FILES_IS_BUILT) {
      entries.push({
        text: 'Add a file to it',
        unavailable: offline,
        run: () => openAddFiles(this.surfaces, { modelId, revisionId: revision.id }),
      });
    }

    if (revision.view_file_id) {
      entries.push({
        text: 'Download its file',
        unavailable: offline,
        run: () => this.actions.download(revision),
      });
    }

    const refusal = revision.delete_refusal
      ? DELETE_REASONS[revision.delete_refusal as never]
      : null;

    entries.push('separator', {
      text: 'Delete revision',
      danger: true,
      unavailable: offline ?? refusal ?? undefined,
      run: () => this.actions.delete(revision, origin),
    });

    return entries;
  }

  /** The one in use on the right, the other one on the left. */
  private compare(revision: Revision, other: Revision): void {
    const [left, right] = revision.is_in_use ? [other, revision] : [revision, other];

    void this.router.navigate([modelLinks.compare(this.store.modelId()!)], {
      queryParams: { a: left.id, b: right.id },
    });
  }

  protected readonly addRevisionLink = computed(() =>
    ADD_REVISION_IS_BUILT ? modelLinks.addRevision(this.store.modelId()!) : null,
  );
}
