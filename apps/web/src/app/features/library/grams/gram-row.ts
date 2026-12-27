/** One model under "Filament needed", for its plate that needs the least (boards G36 and G37). */
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, input, viewChild } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';

import { Viewport } from '../../../core/shell/viewport';
import { Status } from '../../../shared/ui/feedback';
import { plannerLinks } from '../../planner/data/planner-links';
import { libraryLinks } from '../data/library-links';
import { ModelRow } from '../list/model-row';
import { LongPress } from '../tiles/long-press';
import { GramRow, aboutPlate, gramsWords, rowName, sourceWords, spoolWords } from './gram-text';
import { RowMenuButton } from './row-menu-button';

@Component({
  selector: 'app-gram-row',
  imports: [LongPress, ModelRow, NgTemplateOutlet, RouterLink, RowMenuButton, Status],
  templateUrl: './gram-row.html',
  host: { class: 'block' },
})
export class GramRowView {
  readonly row = input.required<GramRow>();

  /** The models of the rows around it, in order, for ticking a range. */
  readonly listedIds = input<readonly string[]>([]);

  protected readonly viewport = inject(Viewport);

  /** Below 1100 px the row's button stands under the texts (D1). */
  protected readonly isButtonUnder = computed(
    () => this.viewport.isPhone() || this.viewport.isCompact(),
  );

  private readonly menu = viewChild(RowMenuButton);

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  protected readonly shown = computed(() => ({ ...this.row().model, name: rowName(this.row()) }));

  protected readonly about = computed(() => aboutPlate(this.row()));

  protected readonly grams = computed(() => gramsWords(this.row()));

  protected readonly source = computed(() => sourceWords(this.row()));

  protected readonly spools = computed(() =>
    spoolWords(this.row(), this.clock.now() + this.serverClock.offsetMs()),
  );

  protected readonly modelLink = computed(() => libraryLinks.model(this.row().model.id));

  /**
   * One button: "Open plan" for a planned plate, "Print again" after a Good print, else "Plan a
   * print"; none without its page.
   */
  protected readonly print = computed(() => {
    const { model, planned } = this.row();

    if (planned) {
      return { link: plannerLinks.plan, words: 'Open plan' };
    }

    const isPrinted = model.good_prints > 0;
    const link = isPrinted ? libraryLinks.printAgain(model.id) : libraryLinks.planPrint(model.id);

    if (!link || !model.has_file || model.needed_parts > 1) {
      return null;
    }

    return { link, words: isPrinted ? 'Print again' : 'Plan a print' };
  });

  protected openMenu(origin: HTMLElement): void {
    this.menu()?.open(origin);
  }
}
