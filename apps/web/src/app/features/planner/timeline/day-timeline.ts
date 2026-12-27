import {
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';

import { localDay } from '../../../core/format/instant';
import { markColour } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import type { SwapHours, TimelineBar } from '../data/plan-types';
import { dayMonth, shortDay } from '../text/when-text';
import { DAYS_SHOWN, type Piece, barText, dayRows, weekFrom } from './day-rows';

/** Width of a track before it is measured. */
const TRACK_PX = 600;

/** The day by day picture of a plan (D5, "Day timeline"). One image; the lists hold the facts. */
@Component({
  selector: 'app-day-timeline',
  imports: [Icon],
  host: { class: 'col g8' },
  template: `
    <div class="col g8" role="img" [attr.aria-label]="description()">
      @for (row of shown(); track row.day) {
        <div class="day" aria-hidden="true">
          <div class="s">
            <b class="block">{{ weekdayOf(row.day) }}</b>

            <span class="m">{{ dateOf(row.day) }}</span>
          </div>

          <div class="track max-[899.98px]:!h-11" [style.width.%]="row.width">
            @for (span of row.swap; track $index) {
              <span class="home" [style.left.%]="span.left" [style.width.%]="span.width"></span>
            }

            @for (piece of row.pieces; track piece.bar.runId) {
              <span
                class="pr"
                [class.cl]="piece.cutStart"
                [class.cr]="piece.cutEnd"
                [style.left.%]="piece.left"
                [style.width.%]="piece.width"
                [style.background]="piece.bar.colourHex ?? 'var(--surface)'"
                [style.color]="textColour(piece.bar.colourHex)"
                [attr.title]="piece.bar.label"
              >
                @if (iconOf(piece.bar); as icon) {
                  <app-icon [name]="icon" />
                }

                {{ text(piece) }}
              </span>
            }

            @if (row.now !== null) {
              <span class="now" [style.left.%]="row.now"></span>
            }
          </div>
        </div>

        @if (row.hours !== 24) {
          <p class="s m" aria-hidden="true">
            {{
              row.hours === 23
                ? 'The clock goes forward: 23 hours.'
                : 'The clock goes back: 25 hours.'
            }}
          </p>
        }
      }

      <div class="day" aria-hidden="true">
        <span></span>

        <div class="axis">
          @for (hour of axis; track hour) {
            <span [style.left.%]="(hour / 24) * 100">{{ hour < 10 ? '0' + hour : hour }}:00</span>
          }
        </div>
      </div>
    </div>

    @if (rows().length > daysShown) {
      <button type="button" class="btn sm self-start" (click)="showAll.set(!showAll())">
        {{ showAll() ? 'Show less' : 'Show all ' + rows().length + ' days' }}
      </button>
    }

    <ul class="row wrap g16 s m" aria-label="Key of the picture">
      <li class="row g6">
        <span class="key" style="background: var(--home)"></span>
        You can swap plates
      </li>

      <li class="row g6">
        <span class="key" style="background: var(--away)"></span>
        Away or asleep
      </li>

      <li class="row g6">
        <app-icon name="ruler" />
        Waits for your fit check
      </li>

      @if (nowAt() !== null) {
        <li class="row g6">
          <span class="inline-block h-4 w-0.5" style="background: var(--link)"></span>
          Now
        </li>
      }

      @for (colour of colours(); track colour.name) {
        <li class="row g6">
          <span class="key" [style.background]="colour.hex"></span>
          {{ colour.name }}
        </li>
      }
    </ul>
  `,
  styles: `
    .key {
      display: inline-block;
      width: 18px;
      height: 14px;
      border: 1px solid var(--line-strong);
      border-radius: 3px;
    }
  `,
})
export class DayTimeline {
  readonly bars = input.required<readonly TimelineBar[]>();

  readonly hours = input.required<readonly SwapHours[]>();

  /** Where the line "now" stands; null without one, as in a proposal for later. */
  readonly nowAt = input<string | null>(null);

  /** What the picture says in words. */
  readonly description = input.required<string>();

  protected readonly showAll = signal(false);

  protected readonly daysShown = DAYS_SHOWN;

  protected readonly axis = [0, 6, 12, 18, 24];

  protected readonly rows = computed(() => dayRows(this.bars(), this.hours(), this.nowAt()));

  protected readonly shown = computed(() =>
    this.showAll() ? this.rows() : weekFrom(this.rows(), this.nowAt() ?? null),
  );

  protected readonly colours = computed(() => {
    const found = new Map<string, string>();

    for (const bar of this.bars()) {
      if (bar.colourName && bar.colourHex) {
        found.set(bar.colourName, bar.colourHex);
      }
    }

    return [...found].map(([name, hex]) => ({ name, hex }));
  });

  private readonly trackPx = signal(TRACK_PX);

  constructor() {
    const element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    const destroy = inject(DestroyRef);

    afterNextRender(() => {
      if (typeof ResizeObserver === 'undefined') {
        return;
      }

      const observer = new ResizeObserver(() => {
        const track = element.querySelector('.track')?.parentElement;

        if (track?.clientWidth) {
          // The day's name takes 88 px beside the track.
          this.trackPx.set(track.clientWidth - 88);
        }
      });

      observer.observe(element);
      destroy.onDestroy(() => observer.disconnect());
    });
  }

  protected weekdayOf(day: string): string {
    return day === localDay(this.nowAt()) ? 'Today' : shortDay(day);
  }

  protected dateOf(day: string): string {
    return dayMonth(day);
  }

  protected text(piece: Piece): string {
    return barText(piece, this.trackPx());
  }

  protected iconOf(bar: TimelineBar): 'x' | 'check' | 'ruler' | null {
    if (bar.isFailed) {
      return 'x';
    }

    if (bar.isFinished) {
      return 'check';
    }

    return bar.waitsForFit ? 'ruler' : null;
  }

  protected textColour(hex: string | null): string {
    if (hex === null) {
      return 'var(--ink)';
    }

    // White marks go on dark filament, dark ones on light.
    return markColour(hex).startsWith('rgba(255') ? '#fff' : '#1b1e1c';
  }
}
