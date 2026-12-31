import { _IdGenerator } from '@angular/cdk/a11y';
import { BreakpointObserver } from '@angular/cdk/layout';
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { map } from 'rxjs';

import { Button } from '../../../shared/ui/button/button';
import { Note, ProblemBlock, Status } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { Surfaces, Tooltip } from '../../../shared/ui/surface';
import { SideChosen, SideField, openChooseSides } from './choose-sides';
import { ComparePreviews } from './compare-previews';
import { CompareTable } from './compare-table';
import type {
  CompareAction,
  CompareRequest,
  CompareShown,
  CompareSide,
  Comparison,
  RevisionChoice,
} from './compare-types';
import {
  asksBeforeUse,
  fitWords,
  isTwoModels,
  mainButton,
  messagesOf,
  overlayWords,
  phoneOverlayWords,
  scaleWords,
  sideName,
  titleOf,
} from './compare-words';
import { SwitchChoice, ViewSwitch } from './view-switch';

/** The phone layout of the model pages (D2.md, "Layout"). */
const PHONE_LAYOUT = '(width < 640px)';

/** Where the slider of the overlay starts: the right one stands out. */
const STANDS_OUT_AT_FIRST = 80;

/**
 * Compare two revisions, or two models (docs/design/D2.md, "Compare", boards A8 and M22 to M26).
 * The page that uses it loads the comparison, keeps the choices in the address and does what is
 * asked: nothing here navigates or saves.
 */
@Component({
  selector: 'app-compare-page',
  imports: [
    Button,
    ComparePreviews,
    CompareTable,
    Icon,
    Note,
    RouterLink,
    SideField,
    Status,
    Tooltip,
    ViewSwitch,
  ],
  templateUrl: './compare-page.html',
  host: { class: 'block' },
})
export class ComparePage {
  readonly comparison = input.required<Comparison>();

  /** The revisions of the model on that side, in the order of the model page. */
  readonly leftChoices = input.required<readonly RevisionChoice[]>();

  readonly rightChoices = input.required<readonly RevisionChoice[]>();

  /** `view=` of the address. */
  readonly shown = input<CompareShown>('side');

  /** Where the name of the model leads; without it the name is plain text. */
  readonly modelLink = input<string | null>(null);

  /** What can be done now. Only these get a button. */
  readonly actions = input<readonly CompareAction[]>([]);

  readonly shownChange = output<CompareShown>();

  readonly chosen = output<SideChosen>();

  readonly swapped = output<void>();

  readonly requested = output<CompareRequest>();

  protected readonly sliderId = inject(_IdGenerator).getId('stands-out-');

  protected readonly isPhone = toSignal(
    inject(BreakpointObserver)
      .observe(PHONE_LAYOUT)
      .pipe(map((state) => state.matches)),
    { requireSync: true },
  );

  protected readonly standsOut = signal(STANDS_OUT_AT_FIRST);

  /** A phone has no slider, and its text names the solid one: always the same. */
  protected readonly drawnStandsOut = computed(() =>
    this.isPhone() ? STANDS_OUT_AT_FIRST : this.standsOut(),
  );

  /** Said by the previews: why Overlay is grey, and whether both shapes are there. */
  protected readonly overlayProblem = signal<string | null>(null);

  protected readonly areBothShown = signal(false);

  protected readonly isTwoModels = computed(() => isTwoModels(this.comparison()));

  protected readonly title = computed(() => titleOf(this.comparison()));

  protected readonly messages = computed(() => messagesOf(this.comparison()));

  protected readonly isOverlay = computed(
    () => this.shown() === 'overlay' && this.overlayProblem() === null,
  );

  protected readonly button = computed(() => {
    const button = mainButton(this.comparison());

    return button && this.actions().includes(button.action) ? button : null;
  });

  protected readonly wideChoices = computed<SwitchChoice[]>(() => [
    { value: 'side', text: 'Side by side', unavailable: null },
    { value: 'overlay', text: 'Overlay', unavailable: this.overlayProblem() },
  ]);

  protected readonly phoneChoices = computed<SwitchChoice[]>(() => {
    const { left, right } = this.comparison();

    return [
      { value: 'a', text: sideName(left, false), unavailable: null },
      { value: 'b', text: sideName(right, false), unavailable: null },
      { value: 'overlay', text: 'Both', unavailable: this.overlayProblem() },
    ];
  });

  /** A phone shows one at a time, so side by side starts with the left one. */
  protected readonly phoneShown = computed<CompareShown>(() => {
    if (this.isOverlay()) {
      return 'overlay';
    }

    return this.shown() === 'b' ? 'b' : 'a';
  });

  protected readonly phoneSide = computed(() => {
    const { left, right } = this.comparison();

    return this.phoneShown() === 'a' ? left : right;
  });

  protected readonly phoneOverlayWords = computed(() => phoneOverlayWords(this.comparison()));

  protected readonly sliderWords = computed(() =>
    overlayWords(this.comparison(), this.standsOut()),
  );

  protected readonly scaleText = computed(() =>
    this.areBothShown() ? scaleWords(this.comparison(), this.isOverlay()) : null,
  );

  /** A phone shows one at a time, so only a scale that differs is worth a word. */
  protected readonly phoneViewText = computed(() => {
    if (this.isOverlay()) {
      return this.phoneOverlayWords();
    }

    const { left, right } = this.comparison();
    const isScaleUnknown = left.factor === null || right.factor === null;

    return (
      (isScaleUnknown ? this.scaleText() : null) ??
      'The view stays still when you switch, so you see what changed.'
    );
  });

  protected readonly fitWords = fitWords;

  protected readonly sideName = sideName;

  private readonly surfaces = inject(Surfaces);

  protected slide(event: Event): void {
    this.standsOut.set(Number((event.target as HTMLInputElement).value));
  }

  protected pressMain(): void {
    const button = this.button();
    const { right } = this.comparison();

    if (button) {
      this.requested.emit({
        action: button.action,
        revisionId: right.revisionId,
        asksFirst: button.action === 'use' && asksBeforeUse(right),
      });
    }
  }

  protected setUnit(side: CompareSide): void {
    this.requested.emit({ action: 'set_unit', revisionId: side.revisionId, asksFirst: false });
  }

  protected chooseOthers(event: Event): void {
    openChooseSides(this.surfaces, event.currentTarget as HTMLElement, {
      left: computed(() => ({
        choices: this.leftChoices(),
        chosenId: this.comparison().left.revisionId,
      })),
      right: computed(() => ({
        choices: this.rightChoices(),
        chosenId: this.comparison().right.revisionId,
      })),
      choose: (chosen) => this.chosen.emit(chosen),
    });
  }
}

/** An old link to a model with one revision (board M24.8). */
@Component({
  selector: 'app-compare-one-revision',
  imports: [Button, ProblemBlock, RouterLink],
  template: `
    <app-problem-block
      icon="compare"
      heading="Nothing to compare yet"
      text="This model has one revision. Add a second one to see what changed."
      [level]="1"
    >
      @if (canAdd()) {
        <button appButton kind="primary" (click)="added.emit()">Add a revision</button>
      }

      @if (modelLink(); as link) {
        <a class="btn" [routerLink]="link">Back to the model</a>
      }
    </app-problem-block>
  `,
})
export class CompareOneRevision {
  readonly modelLink = input<string | null>(null);

  readonly canAdd = input(false);

  readonly added = output<void>();
}
