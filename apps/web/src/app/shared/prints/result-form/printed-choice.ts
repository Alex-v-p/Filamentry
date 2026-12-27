/** What a chosen model means for the log: a plate, or a revision of a part (D6, "Log a print"). */
import type { components } from '../../../core/api/generated/api';
import type { PrintedThing } from './answers';

type Schemas = components['schemas'];

export type ModelRow = Schemas['ModelSummary'];

export type ModelDetail = Schemas['ModelDetail'];

export type Plate = Schemas['PlateOut'];

export interface PrintedOption {
  label: string;

  printed: PrintedThing;
}

/**
 * The choices a model leaves: its plates, else the revisions of its parts. One choice is taken at
 * once.
 */
export function printedOptions(model: ModelDetail, plates: readonly Plate[]): PrintedOption[] {
  if (plates.length) {
    return plates.map((plate) => ({
      label: plate.plan?.plate ? `${plate.name}, in your plan` : plate.name,
      printed: {
        name: model.name,
        detail: plate.name,
        plateId: plate.plate_id,
        plannedRunId: plate.plan?.plate.planned_run_id,
      },
    }));
  }

  return model.parts.flatMap((part) =>
    part.revisions
      .filter((revision) => !revision.archived)
      .map((revision) => {
        const name = part.name ?? model.name;

        return {
          label: `${name}, ${revision.label}`,
          printed: { name: model.name, detail: revision.label, revisionId: revision.id },
        };
      }),
  );
}
