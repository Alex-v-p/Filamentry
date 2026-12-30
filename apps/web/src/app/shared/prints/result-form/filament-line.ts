import { Component, computed, input, output } from '@angular/core';

import { formatTime } from '../../../core/format/instant';
import { ErrorText } from '../../ui/forms';
import { FilamentDot } from '../../ui/filament';
import { Icon } from '../../ui/icon/icon';
import type { WeighedAnswer } from './answers';
import type { LineEntry } from './form-state';
import { gramsLabel, wholePrint } from './line-values';
import {
  leftOutSentence,
  lineSubtitle,
  overSentence,
  usedAfterLabel,
  weighedIntro,
  wholePrintText,
} from './words';
import type { SpoolEffect } from './api-types';

/** One spool of the print: the question about a weighing, and its grams. */
@Component({
  selector: 'app-filament-line',
  imports: [ErrorText, FilamentDot, Icon],
  host: { class: 'col g8 border-t border-line py-3.5' },
  template: `
    @if (line().state.countedAfter; as moment) {
      <p class="s m">
        Counted after your weighing of {{ time(moment) }} ·
        <button type="button" class="link" (click)="changeTime.emit()">Change</button>
      </p>
    }
    @if (question(); as question) {
      <fieldset class="col g4 pb-2" [attr.aria-describedby]="id() + '-asked'">
        <legend class="sr">Weighed during the print</legend>

        <p class="s" [id]="id() + '-asked'">{{ intro() }}</p>

        <p class="lab">
          {{
            question.seen_running
              ? 'Do you know what came off after that?'
              : 'Was the print done when you weighed it?'
          }}
        </p>

        @for (option of weighOptions(); track option.value) {
          <label class="radio">
            <input
              type="radio"
              [name]="id() + '-weighed'"
              [checked]="line().state.weighed === option.value"
              [disabled]="
                line().state.timedAnswer !== null && line().state.timedAnswer !== option.value
              "
              [attr.aria-disabled]="locked() || null"
              (change)="answered.emit(option.value)"
              (click)="holdWhileLocked($event)"
            />

            <span>
              {{ option.text }}

              @if (option.detail) {
                <span class="s m block">{{ option.detail }}</span>
              }
            </span>
          </label>
        }

        @if (weighingError()) {
          <app-error-text role="alert">{{ weighingError() }}</app-error-text>
        }
      </fieldset>
    }

    <div class="row g12">
      @if (line().state.spool; as spool) {
        <app-filament-dot [size]="32" [colour]="spool.colour_hex" />
      } @else {
        <app-icon name="q" />
      }

      <div class="grow">
        <label class="b" [for]="id()">
          {{ spool()?.label ?? 'Unknown spool' }}

          @if (spool()?.code; as code) {
            <span class="m font-normal whitespace-nowrap">{{ code }}</span>
          }
        </label>

        <p class="s m">{{ subtitle() }}</p>
      </div>

      <button
        type="button"
        class="btn quiet min-h-11"
        data-change-spool
        [attr.aria-label]="
          spool() ? 'Change ' + spool()!.label + ' for another spool' : 'Choose the spool'
        "
        [attr.aria-disabled]="locked() || null"
        (click)="change($event)"
      >
        {{ spool() ? 'Change' : 'Choose' }}
      </button>

      @if (line().state.isAdded) {
        <button
          type="button"
          class="btn icon quiet min-h-11 min-w-11"
          [attr.aria-label]="'Take ' + (spool()?.label ?? 'this spool') + ' away'"
          [attr.aria-disabled]="locked() || null"
          (click)="removed.emit()"
        >
          <app-icon name="x" />
        </button>
      }
    </div>

    @if (!spoolOnly()) {
      @if (line().state.isAfterOnly && question()) {
        <span class="lab">{{ afterLabel() }}</span>
      }

      <div class="row g8">
        <div class="input grow gap-2" [class.err]="error()">
          @if (line().state.isSlicerValue) {
            <span class="m" aria-label="Estimated">≈</span>
          }
          <input
            data-grams
            [id]="id()"
            type="text"
            inputmode="decimal"
            autocomplete="off"
            placeholder="Unknown"
            [readOnly]="locked()"
            [value]="line().state.grams"
            [attr.aria-describedby]="id() + '-help'"
            (input)="type($event)"
            (keydown.enter)="entered.emit($event)"
          />
          <span class="m">g</span>
        </div>

        @if (line().state.leftOut) {
          <button
            type="button"
            class="btn min-h-11"
            [attr.aria-disabled]="locked() || null"
            (click)="toggleUnknown()"
          >
            {{ line().state.isUnknown ? 'Restore' : 'Clear earlier amount' }}
          </button>
        }
      </div>
    }

    <div [id]="id() + '-help'">
      @if (leftOut(); as sentence) {
        <p class="s m">{{ sentence }}</p>
      }

      @if (error()) {
        <app-error-text role="alert">{{ error() }}</app-error-text>
      } @else if (over(); as over) {
        <p class="st warn s" role="alert">
          <app-icon name="warn" />
          {{ sentenceForOver(over) }}
        </p>
      } @else if (spool() === null && line().state.grams) {
        <p class="s m">
          {{
            manual()
              ? 'Choose a spool later in Filament. Stock stays unchanged.'
              : 'Usage saved with the print. Possible spools are held until checked.'
          }}
        </p>
      } @else if (line().state.note && !spoolOnly()) {
        <p class="s m">{{ line().state.note }}</p>
      }
    </div>

    @if (whole(); as whole) {
      <p class="s">
        <b>{{ whole.lead }}</b>
        <span class="m">{{ ' ' + whole.detail }}</span>
      </p>
    }
  `,
})
export class FilamentLine {
  readonly line = input.required<LineEntry>();

  readonly id = input.required<string>();

  /** Still printing: only the spool is asked. */
  readonly spoolOnly = input(false);

  readonly locked = input(false);

  readonly error = input<string | null>(null);

  readonly weighingError = input<string | null>(null);

  /** After a first press of the main button: more than the spool should hold. */
  readonly over = input<SpoolEffect | null>(null);

  protected readonly time = formatTime;
  readonly changeTime = output<void>();
  readonly manual = input(false);
  readonly typed = output<string>();

  readonly unknownChosen = output<boolean>();

  readonly answered = output<WeighedAnswer>();

  readonly spoolAsked = output<HTMLElement>();

  readonly removed = output<void>();

  readonly entered = output<Event>();

  protected readonly spool = computed(() => this.line().state.spool);

  protected readonly subtitle = computed(() => lineSubtitle(this.line()));

  protected readonly question = computed(() => this.line().state.question);

  protected readonly intro = computed(() => {
    const question = this.question()!;

    return weighedIntro(
      this.spool()?.label ?? 'this spool',
      question.weighed_at,
      question.seen_running,
    );
  });

  protected readonly afterLabel = computed(() => usedAfterLabel(this.question()!.weighed_at));

  protected readonly weighOptions = computed<
    { value: WeighedAnswer; text: string; detail: string }[]
  >(() => {
    if (this.question()?.seen_running) {
      return [
        { value: 'no', text: 'Yes, I enter only that', detail: '' },
        { value: 'unknown', text: 'I don’t know', detail: '' },
      ];
    }

    return [
      { value: 'yes', text: 'Yes', detail: 'All of it is in the weighing' },
      { value: 'no', text: 'No', detail: 'You enter only what came after it' },
      { value: 'unknown', text: 'I don’t know', detail: 'Nothing comes off' },
    ];
  });

  protected readonly whole = computed(() => {
    const { state } = this.line();
    const question = this.question();

    if (!state.isAfterOnly || !question || !state.grams) {
      return null;
    }

    const after = state.grams;

    return wholePrintText(wholePrint(question.first_part_g, after), question.first_part_g, after);
  });

  protected readonly leftOut = computed(() => {
    const { leftOut } = this.line().state;

    return leftOut && !this.spoolOnly() ? leftOutSentence(leftOut) : null;
  });

  protected readonly sentenceForOver = overSentence;

  /** A method, because a handler in the template that gives false stops every click. */
  protected holdWhileLocked(event: Event): void {
    if (this.locked()) {
      event.preventDefault();
    }
  }

  protected type(event: Event): void {
    this.typed.emit((event.target as HTMLInputElement).value);
  }

  protected toggleUnknown(): void {
    if (!this.locked()) {
      this.unknownChosen.emit(!this.line().state.isUnknown);
    }
  }

  protected change(event: Event): void {
    if (!this.locked()) {
      this.spoolAsked.emit(event.currentTarget as HTMLElement);
    }
  }
}
