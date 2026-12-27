import type { PlanItem } from '../data/planner-store';

/** More names than this are counted in place of named. */
const NAMED = 3;

export function waitingHeading(total: number): string {
  return total === 1 ? '1 project waits for a plan' : `${total} projects wait for a plan`;
}

/** `"NAS enclosure and Split Ethernet sleeve"`, for many `"A, B, C and 4 more"`. */
export function waitingNames(items: readonly PlanItem[], total: number): string {
  const names = items.slice(0, NAMED).map((item) => item.model_name ?? 'Unknown model');
  const more = total - names.length;

  if (more > 0) {
    return `${names.join(', ')} and ${more} more`;
  }

  const last = names.pop();

  return names.length > 0 ? `${names.join(', ')} and ${last}` : (last ?? '');
}

/** `"3 prints, 2 sets"`, and how many have not started when some have. */
export function printsText(item: PlanItem): string {
  const total = item.prints_total === 1 ? '1 print' : `${item.prints_total} prints`;
  const sets = item.sets > 1 ? `, ${item.sets} sets` : '';
  const started = item.prints_waiting < item.prints_total;

  return `${total}${sets}${started ? `, ${item.prints_waiting} not started` : ''}`;
}

/** What an open project says at the end of its row. Null: it still holds filament for a print. */
export function openStatus({ progress }: PlanItem): string | null {
  if (progress.has_print_to_confirm) {
    return 'Print to confirm';
  }

  if (progress.is_printing) {
    return 'Printing now';
  }

  return progress.holds_filament ? null : 'Not planned';
}

/** Only when that is known of every project, also of those that aren't loaded. */
export function isNothingReserved(items: readonly PlanItem[], total: number): boolean {
  return items.length >= total && items.every((item) => !item.progress.holds_filament);
}

export function isDemo(item: PlanItem): boolean {
  const prints = item.plates.flatMap((plate) => plate.prints);

  return prints.length > 0 && prints.every((print) => print.is_demo);
}
