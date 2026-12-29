/**
 * Which parts of a model, how many sets, and whether pieces printed before count (board Q21, as far
 * as adding models and "Parts and colours" need it). Saves nothing: the page around it does.
 */
import {
  Component,
  ElementRef,
  afterRenderEffect,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
  viewChild,
} from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadState, Note } from '../../../shared/ui/feedback';
import {
  CheckboxField,
  ErrorText,
  RadioField,
  SegmentedField,
  StepperField,
} from '../../../shared/ui/forms';
import {
  type AskedPieces,
  type PiecesAnswer,
  type PiecesQuestion,
  answersFor,
  askedPieces,
  firstAnswerText,
  openQuestions,
} from './older-pieces';

type PartOut = components['schemas']['PartOut'];

export interface PartsValue {
  sets: number;

  /** The ticked parts. Null: as the page opens, without the optional ones. */
  included: string[] | null;

  chosen: Record<string, boolean>;

  /** With `asksEachPart`: what the owner said per part. A part without an entry isn't answered. */
  picks?: Record<string, boolean>;
}

export interface PartsDone {
  value: PartsValue;

  /** Empty for a model with one part. */
  parts: { part_id: string; is_included: boolean }[];

  answers: PiecesAnswer[];

  questions: PiecesQuestion[];
}

interface Loaded {
  name: string;

  parts: PartOut[];
}

export const freshParts = (): PartsValue => ({ sets: 1, included: null, chosen: {} });

@Component({
  selector: 'app-parts-choice',
  imports: [
    Button,
    CheckboxField,
    ErrorText,
    LoadContent,
    LoadState,
    Note,
    RadioField,
    SegmentedField,
    StepperField,
  ],
  host: { class: 'col g24 max-w-[620px]' },
  templateUrl: './parts-choice.html',
})
export class PartsChoice {
  private readonly api = inject(ApiClient);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef);

  private readonly title = viewChild<ElementRef<HTMLElement>>('title');

  readonly modelId = input.required<string>();

  readonly initial = input<PartsValue>(freshParts());

  /** The line under the title. */
  readonly line = input('');

  readonly actionText = input.required<string>();

  /** "Parts and colours" of an existing project asks nothing about old pieces. */
  readonly asksPieces = input(true);

  /** For a project whose included parts nobody can tell us: every part is asked, none preset. */
  readonly asksEachPart = input(false);

  readonly busy = input(false);

  /** A refusal of the server, or what went wrong. */
  readonly problem = input<{ heading: string; body: string } | null>(null);

  readonly confirmed = output<PartsDone>();

  /** With what was chosen so far, so that coming back shows it. */
  readonly cancelled = output<PartsValue>();

  protected readonly sets = signal<number | null>(1);

  protected readonly ticked = signal<readonly string[] | null>(null);

  protected readonly chosen = signal<Record<string, boolean>>({});

  protected readonly picks = signal<Record<string, boolean>>({});

  protected readonly pickChoices = [
    { value: true, text: 'Print it' },
    { value: false, text: 'Leave it out' },
  ];

  /** Set by the main button while questions are open. */
  protected readonly tried = signal(false);

  protected readonly model = createResource<string, Loaded>({
    params: () => this.modelId(),
    load: (id) => this.api.get('/api/v1/library/models/{model_id}', { path: { model_id: id } }),
  });

  private readonly allParts = computed(() => this.model.data()?.parts ?? []);

  /** The parts with a file, which are the only ones a choice is sent for. */
  protected readonly parts = computed(() =>
    this.allParts().filter((part) => part.best_revision_id !== null),
  );

  protected readonly partsWithoutFile = computed(() =>
    this.allParts().filter((part) => part.best_revision_id === null),
  );

  /** The server counts every part, also one without a file. */
  protected readonly hasSeveral = computed(() => this.allParts().length > 1);

  protected readonly included = computed(() => {
    if (this.asksEachPart()) {
      return this.parts()
        .filter((part) => this.picks()[part.id])
        .map((part) => part.id);
    }

    return (
      this.ticked() ??
      this.parts()
        .filter((part) => part.kind !== 'optional')
        .map((part) => part.id)
    );
  });

  protected readonly openPart = computed(
    () => this.asksEachPart() && this.parts().some((part) => this.picks()[part.id] === undefined),
  );

  private readonly pieces = createResource<
    { model: string; sets: number; part: string[] } | undefined,
    { questions: PiecesQuestion[] }
  >({
    params: () => {
      const sets = this.sets();
      const part = this.hasSeveral() ? [...this.included()] : [];
      const isReady = this.asksPieces() && this.hasSeveral() && sets !== null && part.length > 0;

      return isReady ? { model: this.modelId(), sets, part } : undefined;
    },
    load: (asked) =>
      this.api.get('/api/v1/planner/models/{model_id}/printed-before', {
        path: { model_id: asked!.model },
        query: { sets: asked!.sets, part: asked!.part },
      }),
    keepPrevious: true,
  });

  protected readonly asked = computed<AskedPieces[]>(() =>
    this.hasSeveral() && this.asksPieces() ? askedPieces(this.pieces.data()?.questions ?? []) : [],
  );

  protected readonly openCount = computed(() => openQuestions(this.asked(), this.chosen()).length);

  protected readonly firstAnswer = computed(() => firstAnswerText(this.openCount()));

  protected readonly noPart = computed(
    () => this.hasSeveral() && !this.openPart() && this.included().length === 0,
  );

  constructor() {
    effect(() => {
      const initial = this.initial();

      this.modelId();
      untracked(() => {
        this.sets.set(initial.sets);
        this.ticked.set(initial.included);
        this.chosen.set({ ...initial.chosen });
        this.picks.set({ ...initial.picks });
        this.tried.set(false);
      });
    });

    // Focus moves to the title, so that each next model is announced.
    afterRenderEffect(() => this.focusTitle());
  }

  /** For the page around it, after the server said that pieces went elsewhere. */
  askAgain(): void {
    this.chosen.set({});
    this.tried.set(false);
    this.pieces.reload();
  }

  focusTitle(): void {
    this.title()?.nativeElement.focus();
  }

  /** "1 already printed, none to print" (Q24.32). */
  protected printedLine(part: PartOut): string | null {
    const one = this.asked()
      .flatMap((asked) =>
        this.chosen()[asked.key] ? asked.questions : ([] as readonly PiecesQuestion[]),
      )
      .find((question) => part.revisions.some((revision) => revision.id === question.revision_id));

    if (!one) {
      return null;
    }

    const toPrint = Math.max(0, part.quantity * (this.sets() ?? 1) - one.pieces);

    return `${one.pieces} already printed, ${toPrint === 0 ? 'none' : toPrint} to print`;
  }

  protected tick(partId: string, isTicked: boolean): void {
    const others = this.included().filter((id) => id !== partId);

    this.ticked.set(isTicked ? [...others, partId] : others);
  }

  protected pick(partId: string, isIncluded: boolean | null): void {
    if (isIncluded !== null) {
      this.picks.update((picks) => ({ ...picks, [partId]: isIncluded }));
    }
  }

  protected answer(key: string, value: boolean | null): void {
    if (value !== null) {
      this.chosen.update((chosen) => ({ ...chosen, [key]: value }));
    }
  }

  protected value(): PartsValue {
    const ticked = this.ticked();

    return {
      sets: this.sets() ?? 1,
      included: ticked ? [...ticked] : null,
      chosen: this.chosen(),
      picks: this.picks(),
    };
  }

  protected confirm(): void {
    const sets = this.sets();

    if (this.busy() || sets === null || sets < 1 || sets > 99 || this.noPart() || this.openPart()) {
      this.tried.set(true);
      return;
    }

    // Not yet known whether there is something to ask.
    if (this.asksPieces() && this.hasSeveral() && this.pieces.busy()) {
      return;
    }

    if (this.openCount() > 0) {
      this.tried.set(true);
      this.element.nativeElement.querySelector<HTMLElement>('[data-open-question] input')?.focus();
      return;
    }

    this.confirmed.emit({
      value: this.value(),
      parts: this.hasSeveral()
        ? this.parts().map((part) => ({
            part_id: part.id,
            is_included: this.included().includes(part.id),
          }))
        : [],
      answers: answersFor(this.asked(), this.chosen()),
      questions: this.asked().flatMap((asked) =>
        this.chosen()[asked.key] ? [...asked.questions] : [],
      ),
    });
  }
}
