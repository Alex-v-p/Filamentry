import { Component, computed, input } from '@angular/core';

import { formatDuration } from '../../core/format/duration';
import { formatGrams } from '../../core/format/grams';
import type { components } from '../../core/api/generated/api';
import { Status } from '../ui/feedback';
import { stateWords, verdictLines } from './figure-words';

type PlateOutcome = components['schemas']['PlateOutcomeOut'];

const PLACES: Partial<Record<PlateOutcome['place'], string>> = {
  beside: 'Not used yet: the plate keeps the figures it has.',
  new_plate: 'This becomes a new plate.',
  kept: 'The plate keeps what it has.',
};

/** What adding a file does to each plate. Totals are the server's; colours are never added up. */
@Component({
  selector: 'app-outcome-block',
  imports: [Status],
  host: { class: 'block' },
  template: `
    <ul class="panel col">
      @for (plate of shown(); track plate.key) {
        <li class="col g4 border-line px-5 py-4 not-first:border-t">
          <div class="row wrap g12">
            <span class="min-w-40 grow [overflow-wrap:anywhere]">
              <b>{{ plate.title }}</b>
            </span>

            <span class="s num">{{ plate.grams }}</span>

            <span class="s num">{{ plate.time }}</span>

            @if (plate.state) {
              <app-status
                [kind]="plate.state.kind"
                [icon]="plate.state.icon"
                [words]="plate.state.word"
              />
            }
          </div>

          @for (line of plate.colours; track $index) {
            <span class="s m">{{ line }}</span>
          }

          @for (line of plate.lines; track $index) {
            <span class="s m">{{ line }}</span>
          }
        </li>
      }
    </ul>
  `,
})
export class OutcomeBlock {
  readonly plates = input.required<readonly PlateOutcome[]>();

  protected readonly shown = computed(() => this.plates().map((plate) => this.describe(plate)));

  private describe(plate: PlateOutcome) {
    const figures = plate.after;
    const channels = figures?.channels ?? [];
    const colours = channels.map((channel) => {
      const name = [channel.colour_name ?? channel.colour_hex, channel.material]
        .filter(Boolean)
        .join(' ');
      const grams = formatGrams(channel.grams) ?? 'Unknown';

      return `${name || `Filament ${channel.channel}`}: ${grams}`;
    });
    const lines = plate.verdict ? verdictLines(plate.verdict) : [];
    const place = PLACES[plate.place];

    if (place) {
      lines.push(place);
    }

    if (plate.colour_change_waste === 'probably_missing') {
      lines.push('Filament flushed between colours is probably not included.');
    }

    if (plate.shape_not_checked) {
      lines.push('Shape not checked.');
    }

    return {
      key: plate.key,
      title: plate.name ? `Plate ${plate.number}, ${plate.name}` : `Plate ${plate.number}`,
      grams: formatGrams(figures?.total_grams) ?? 'Grams unknown',
      time: formatDuration(figures?.duration_s) ?? 'Time unknown',
      state: figures ? stateWords(figures.state) : null,
      colours: channels.length > 1 || channels.some((one) => one.colour_hex) ? colours : [],
      lines,
    };
  }
}
