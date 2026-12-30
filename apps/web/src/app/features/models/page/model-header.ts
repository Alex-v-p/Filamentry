/** Name, description, star and the buttons Print again, Edit and More (M1, M5). */
import { ResultReceipt } from '../../../shared/prints/result-form/result-receipt';
import { Component, computed, inject } from '@angular/core';
import { Router } from '@angular/router';

import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { QuickPrintActions } from '../../../shared/prints/result-form/quick-print-actions';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { openSuggestTagsDialog } from '../../ai/tags/suggest-tags-dialog';
import { ADD_REVISION_IS_BUILT } from '../adding/open-add-revision';
import { QueueActions } from '../../planner/add-models/queue-actions';
import { isOpen } from '../builds/build-words';
import { modelLinks } from '../data/model-links';
import { ModelStore } from '../data/model-store';
import type { ReasonCode } from '../data/model-types';
import { plannerLinks } from '../../planner/data/planner-links';
import { ARCHIVE_REASONS, PRINT_REASONS, printButtonText } from '../data/model-words';
import { FoldedText } from '../details/folded-text';
import { ADD_FILES_IS_BUILT } from '../files/open-add-files';
import { PRINT_AGAIN_IS_BUILT } from '../print-again/open-print-again';
import { askQuestion } from '../states/question-dialog';
import { ModelActions } from './model-actions';

const NO_CONNECTION = 'No connection.';

@Component({
  selector: 'app-model-header',
  imports: [ResultReceipt, Button, DemoMark, FoldedText, Icon, QueueActions, QuickPrintActions],
  templateUrl: './model-header.html',
})
export class ModelHeader {
  protected readonly store = inject(ModelStore);

  protected readonly connection = inject(Connection);

  protected readonly actions = inject(ModelActions);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  private readonly viewport = inject(Viewport);

  /** `null` while there is nothing to open, or while it isn't known whether a build is open. */
  protected readonly printText = computed(() => {
    const data = this.store.data();

    if (data && this.hasSeveralParts()) {
      if (data.has_good_print) {
        return 'Print again';
      }

      if (!this.store.builds.data()) {
        return null;
      }

      // "Plan a print" is only there without an open build (D10).
      return this.hasOpenBuild() ? 'Open plan' : 'Plan a print';
    }

    return PRINT_AGAIN_IS_BUILT && data ? printButtonText(data) : null;
  });

  /** The server names no button then; the parts to print are chosen first (Q21). */
  private readonly hasSeveralParts = computed(
    () => this.store.data()?.can['print_again'] === 'several_parts',
  );

  private readonly hasOpenBuild = computed(() => this.store.builds.data()?.some(isOpen) ?? false);

  protected readonly printReason = computed(() => {
    const reason = this.store.data()?.can['print_again'];

    return reason ? (PRINT_REASONS[reason] ?? null) : null;
  });

  protected toggleFavourite(origin: EventTarget | null): void {
    const model = this.store.data()!.model;

    this.actions.setFavourite(model, !model.is_favourite, origin as HTMLElement);
  }

  protected planParts(): void {
    void this.router.navigate(...modelLinks.planParts(this.store.modelId()!));
  }

  protected edit(): void {
    void this.router.navigate([modelLinks.edit(this.store.modelId()!)]);
  }

  protected printAgain(): void {
    const modelId = this.store.modelId()!;

    if (this.hasSeveralParts()) {
      if (this.printText() === 'Open plan') {
        void this.router.navigateByUrl(plannerLinks.plan);
        return;
      }

      void this.router.navigate(...modelLinks.planParts(modelId));
    } else {
      void this.router.navigate([modelLinks.printAgain(modelId)]);
    }
  }

  protected openMore(origin: EventTarget | null): void {
    openMenu(this.surfaces, {
      title: `More for ${this.store.data()!.model.name}`,
      origin: origin as HTMLElement,
      entries: this.moreEntries(origin as HTMLElement),
    });
  }

  private explainArchive(reason: ReasonCode, origin: HTMLElement): void {
    void askQuestion(
      this.surfaces,
      {
        title: 'Archive isn’t possible now',
        text: ARCHIVE_REASONS[reason] ?? 'Something still needs this model.',
        keep: 'Close',
        confirm: reason === 'planned' ? 'Open plan' : null,
      },
      origin,
    ).then((openPlanner) => {
      if (openPlanner) {
        void this.router.navigateByUrl(plannerLinks.plan);
      }
    });
  }

  private moreEntries(origin: HTMLElement): MenuEntry[] {
    const data = this.store.data()!;
    const model = data.model;
    const offline = this.connection.isOffline() ? NO_CONNECTION : undefined;
    const hasFiles =
      (this.store.detail.data()?.files.length ?? 0) > 0 ||
      data.revisions.some((revision) => revision.has_file);
    const entries: MenuEntry[] = [];

    const print = this.printText();
    if (print) {
      entries.push({
        text: print,
        unavailable: offline ?? this.printReason() ?? undefined,
        run: () => this.printAgain(),
      });
    }

    if (this.viewport.isPhone()) {
      entries.push({ text: 'Edit', unavailable: offline, link: modelLinks.edit(model.id) });
    }

    if (ADD_REVISION_IS_BUILT) {
      entries.push({
        text: 'Add a revision',
        unavailable: offline,
        link: modelLinks.addRevision(model.id),
      });
    }

    if (ADD_FILES_IS_BUILT) {
      entries.push({
        text: 'Add files',
        unavailable: offline,
        link: modelLinks.addFiles(model.id),
      });
    }

    if (BUILT_PAGES.suggestedTags && !model.is_archived) {
      entries.push({
        text: 'Suggest tags',
        unavailable: offline,
        run: () => void openSuggestTagsDialog(this.surfaces, { modelIds: [model.id] }, origin),
      });
    }

    entries.push(
      {
        text: 'Log a print',
        unavailable: offline,
        run: () => void this.actions.logPrint(model, origin),
      },
      'separator',
      { text: 'Copy link to this page', run: () => void this.actions.copyLink(model) },
    );

    if (hasFiles) {
      entries.push({
        text: 'Download all files',
        unavailable: offline,
        run: () => this.actions.download(`/api/v1/library/models/${model.id}/download`),
      });
    }

    if (!model.is_archived) {
      const reason = data.can['archive'];

      entries.push('separator', {
        text: 'Archive',
        unavailable: offline,
        // Not greyed for a reason, unlike other items: a window says why (D2, "Archive").
        run: () =>
          reason ? this.explainArchive(reason, origin) : this.actions.archive(model, true, origin),
      });
    }

    return entries;
  }
}
