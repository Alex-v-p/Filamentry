/** How a plate of the accepted plan is called and what is held for it. */
import type { components } from '../../../core/api/generated/api';
import { grams } from './words';

export type PlannedPrint = components['schemas']['PlannedPrintOut'];

export function plannedName(print: PlannedPrint): string {
  const name = print.name ?? (print.part_names.join(', ') || null);

  if (print.number) {
    return name ? `Plate ${print.number}, ${name}` : `Plate ${print.number}`;
  }

  return name ?? 'A plate without a name';
}

/** `"27 g on Black A"`. An amount that isn't held is never shown as 0. */
export function plannedSpools(print: PlannedPrint): string[] {
  return print.lines.map((line) => {
    const spool = line.spool_label ?? 'no spool chosen yet';

    return line.reserved_g === null
      ? `Nothing held, ${spool}`
      : `${grams(line.reserved_g)} on ${spool}`;
  });
}
