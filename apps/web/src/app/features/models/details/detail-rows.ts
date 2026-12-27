/** The rows of Details in their order (D2, "Layout"). */
import { formatWhen } from '../../../shared/ui/numbers';
import type { MaterialView, ModelPageView } from '../data/model-types';

const OTHER_NAMES_SHOWN = 3;

/** "PETG black"; `null` when nothing is known of the material. */
export function materialText(material: MaterialView | null): string | null {
  const names = (material?.filaments ?? []).map((filament) =>
    [filament.material, filament.colour_name].filter(Boolean).join(' '),
  );

  return names.filter(Boolean).join(', ') || null;
}

/** Where the material comes from, when it isn't the slicer file of the revision. */
export function materialNote(material: MaterialView | null): string | null {
  if (!material) {
    return null;
  }

  if (material.origin === 'entered') {
    return 'Entered by you';
  }

  if (material.origin === 'slicer' || !material.revision_label) {
    return null;
  }

  return material.print_failed
    ? `From the failed print of ${material.revision_label}`
    : `From your last print, revision ${material.revision_label}`;
}

export function otherNamesText(names: readonly string[], isOpen: boolean): string {
  if (isOpen || names.length <= OTHER_NAMES_SHOWN) {
    return names.join(', ');
  }

  const shown = names.slice(0, OTHER_NAMES_SHOWN).join(', ');

  return `${shown} and ${names.length - OTHER_NAMES_SHOWN} more`;
}

export function sizeSetOn(page: ModelPageView, nowMs: number): string | null {
  return formatWhen(page.size?.set_at, nowMs)?.text ?? null;
}

/** A licence says nothing about a design of your own. */
export function showsLicence(page: ModelPageView): boolean {
  return page.model.licence !== 'Own design';
}
