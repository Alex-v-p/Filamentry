/**
 * "Your plan" (docs/design/D3.md, "Effect on the plan"): what the figures of a plate mean for its
 * prints in the accepted plan. The server does the sums; the accepted plan never changes here.
 */
import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { components } from '../../../core/api/generated/api';
import { formatGramsAmount } from '../../../shared/ui/numbers';
import { plannerLinks } from '../../planner/data/planner-links';

export type FiguresEffect = components['schemas']['FiguresEffectOut'];

type FiguresLine = components['schemas']['FiguresLineOut'];

/** D3: at most three plates are named, then "and 2 more". */
const MOST_PLATES = 3;

export interface PlanLine {
  text: string;

  isWarning: boolean;
}

function grams(value: string | null): string {
  return formatGramsAmount(value, 'exact') ?? 'Unknown';
}

function plateName(effect: FiguresEffect): string {
  return effect.plate.name ?? (effect.plate.number ? `plate ${effect.plate.number}` : 'the plate');
}

function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** What several prints ask of one spool together, with how many of them ask. */
interface SpoolExtra {
  grams: number;

  lines: number;
}

/** Summed in thousandths, so that no rounding decides whether a spool has room. */
function extraOfSpool(lines: readonly FiguresLine[], spoolId: string): SpoolExtra {
  const asking = lines.filter((line) => line.spool_id === spoolId && Number(line.more_g) > 0);
  const thousandths = asking.reduce((sum, line) => sum + Math.round(Number(line.more_g) * 1000), 0);

  return { grams: thousandths / 1000, lines: asking.length };
}

function roomWords(line: FiguresLine, extra: SpoolExtra, missesWaste: boolean): string {
  const spool = line.spool_label;
  const total = grams(extra.grams.toFixed(3));
  const isShared = extra.lines > 1;

  if (line.room_g === null) {
    return `It isn’t known whether ${spool} has room.`;
  }

  if (Number(line.room_g) >= extra.grams) {
    if (missesWaste) {
      return `For ${spool}.`;
    }

    return isShared
      ? `${spool} still has room for the ${total} more they need together.`
      : `${spool} still has room.`;
  }

  return isShared
    ? `${spool} has no room for the ${total} more they need together.`
    : `${spool} has no room for ${total} more.`;
}

function lineWords(
  line: FiguresLine,
  plate: string,
  extra: SpoolExtra,
  missesWaste: boolean,
): PlanLine {
  if (line.needed_g === null || line.more_g === null) {
    return {
      text: `It isn’t known what ${plate} needs. ${grams(line.reserved_g)} is reserved.`,
      isWarning: true,
    };
  }

  if (Number(line.more_g) <= 0) {
    return {
      text: `${grams(line.reserved_g)} is reserved for ${plate}, still enough.`,
      isWarning: false,
    };
  }

  const more = grams(line.more_g);
  const room = roomWords(line, extra, missesWaste);

  return {
    text:
      `${more} more than reserved. ${capital(plate)} needs ${grams(line.needed_g)}, and ` +
      `${grams(line.reserved_g)} is reserved: ${more} more. ${room}`,
    isWarning: true,
  };
}

/** Without waste in the figures nothing is ever "enough" (B34.20). */
function withoutWaste(lines: readonly FiguresLine[]): PlanLine {
  const amounts = lines.map((line) => `${grams(line.reserved_g)} ${line.spool_label}`);
  const spools = new Set(lines.map((line) => line.spool_id)).size;
  const extra =
    spools === 1 ? 'on the spool' : spools === 2 ? 'on both spools' : `on the ${spools} spools`;

  return {
    text:
      `${amounts.join(' and ')} reserved, without colour-change waste. ` + `Keep extra ${extra}.`,
    isWarning: true,
  };
}

/** One entry per plate: copies of a plate say the same, so the same sentence stands once. */
export function planLines(effects: readonly FiguresEffect[]): PlanLine[] {
  const lines: PlanLine[] = [];

  for (const effect of effects.slice(0, MOST_PLATES)) {
    const plate = plateName(effect);

    if (!effect.can_be_planned) {
      lines.push({ text: `${capital(plate)}: can’t be used for a new plan yet.`, isWarning: true });
      continue;
    }

    if (effect.waste_missing && effect.lines.length > 0) {
      lines.push(withoutWaste(effect.lines));
    }

    const spoolLines = effect.lines.map((line) =>
      lineWords(line, plate, extraOfSpool(effect.lines, line.spool_id), effect.waste_missing),
    );

    lines.push(
      ...(effect.waste_missing ? spoolLines.filter((line) => line.isWarning) : spoolLines),
    );
  }

  const rest = effects.length - MOST_PLATES;

  if (rest > 0) {
    lines.push({ text: `and ${rest} more`, isWarning: false });
  }

  return lines.filter((line, index) => lines.findIndex((one) => one.text === line.text) === index);
}

@Component({
  selector: 'app-figures-plan',
  imports: [RouterLink],
  host: { class: 'col g4' },
  template: `
    @if (lines().length > 0) {
      <h3 class="t3">Your plan</h3>

      @for (line of lines(); track line.text) {
        <p class="s" [class.text-warn]="line.isWarning">{{ line.text }}</p>
      }

      @if (saysKept()) {
        <p class="s m">Your planned prints keep their numbers until you update the plan.</p>
      }

      <a class="link self-start" [routerLink]="planLink">Open plan</a>
    }
  `,
})
export class FiguresPlan {
  readonly effects = input.required<readonly FiguresEffect[]>();

  /** On the pages that save new figures (B34.6). */
  readonly saysKept = input(false);

  protected readonly lines = computed(() => planLines(this.effects()));

  protected readonly planLink = plannerLinks.plan;
}
