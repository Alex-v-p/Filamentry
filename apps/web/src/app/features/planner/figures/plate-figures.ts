/** The figures of one plate, as the dialogs that enter or confirm them read and send them. */
import type { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { gramsUp } from '../plates/whole-grams';

type Schemas = components['schemas'];

export type FigureSet = Schemas['FigureSetOut'];

export type Filament = Schemas['FilamentChoiceModel'];

/** One colour of a plate, for which grams are typed. */
export interface FigureLine extends Filament {
  channel: number;
}

export interface TypedFigures {
  /** By channel, in the order of the lines. */
  grams: readonly (string | null)[];
  seconds: number | null;
}

export function filamentName(filament: Filament): string {
  return [filament.colour_name, filament.material].filter(Boolean).join(' ') || 'Filament';
}

function isSame(one: string | null | undefined, other: string | null | undefined): boolean {
  return (one ?? '').toLowerCase() === (other ?? '').toLowerCase();
}

export function isSameFilament(one: Filament, other: Filament): boolean {
  return isSame(one.material, other.material) && isSame(one.colour_name, other.colour_name);
}

/** The figures that count for exactly these filaments. Old or unconfirmed ones never do. */
export function currentFor(
  sets: readonly FigureSet[],
  lines: readonly FigureLine[],
): FigureSet | null {
  const isForThese = (set: FigureSet) => {
    const filaments = set.summary.for_filaments;

    return (
      filaments !== null &&
      filaments.length === lines.length &&
      lines.every((line) => filaments.some((one) => isSameFilament(one, line)))
    );
  };

  return sets.find((set) => set.verdict.state === 'current' && isForThese(set)) ?? null;
}

/** "30 g, 2 h 5 min". Several colours are never added up. */
export function figuresText(set: FigureSet): string {
  const grams =
    set.channels.length > 1
      ? set.channels.map((one) => `${filamentName(one)} ${gramsUp(one.grams) ?? 'unknown'}`)
      : [gramsUp(set.total_grams ?? set.channels[0]?.grams) ?? 'Grams unknown'];

  const time = formatDuration(set.duration_s);
  const estimates = grams.map((text) => text.replace(/(\d[\d,]* g)/, '≈$1'));

  return [...estimates, time ? `≈${time}` : 'print time unknown'].join(', ');
}

export function readFigures(api: ApiClient, plateId: string) {
  return api.get('/api/v1/imports/plates/{plate_id}/figures', { path: { plate_id: plateId } });
}

/** `isOther`: for another filament than the plate has, so its own figures stay as they are. */
export function sendFigures(
  api: ApiClient,
  plateId: string,
  lines: readonly FigureLine[],
  typed: TypedFigures,
  { isOther, idempotencyKey }: { isOther: boolean; idempotencyKey: string },
) {
  const body: Partial<Schemas['ManualEstimateIn']> & { patch?: boolean } = {
    patch: !isOther,
    channels: lines.flatMap((line, index) => {
      const grams = typed.grams[index];
      if (isOther) {
        return [{ ...line, grams }];
      }

      return grams === null ? [] : [{ channel: line.channel, grams }];
    }),
    ...(typed.seconds === null ? {} : { duration_s: typed.seconds }),
    for_filaments: isOther
      ? lines.map(({ material, colour_name }) => ({ material, colour_name }))
      : null,
  };

  return api.post('/api/v1/imports/plates/{plate_id}/estimates', {
    path: { plate_id: plateId },
    // The generated client still requires defaulted fields. Omission preserves unused colours.
    body: body as Schemas['ManualEstimateIn'],
    idempotencyKey,
  });
}
