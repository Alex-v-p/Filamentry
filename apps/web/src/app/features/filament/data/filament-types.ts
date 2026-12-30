/** Short names for what the API of the Filament pages answers. */
import type { components, paths } from '../../../core/api/generated/api';
import type { QuickResult } from '../../../core/api/quick-contracts';

type Schemas = components['schemas'];

export type AmountOut = Schemas['AmountOut'];

export type FilamentList = Schemas['FilamentList'];

export type FilamentSlots = Schemas['FilamentSlots'];

export type LastWeighing = Schemas['LastWeighing'];

export type ObstacleOut = Schemas['ObstacleOut'];

export type SlotOut = Schemas['filamentry__filament__schemas_slots__SlotOut'];

export type SpoolRef = Schemas['SpoolRefOut'];

type Measured = Schemas['MeasuredOut'] & {
  attempt_id?: string | null;
  name?: string | null;
  version?: number | null;
  basis?: string | null;
};

export type WeighResult = Omit<Schemas['WeighResult'], 'measures'> &
  Partial<QuickResult> & {
    measures: Measured | null;
  };

/** The filters and the order of the list, as the server takes them. */
export type FilamentView = NonNullable<paths['/api/v1/filament']['get']['parameters']['query']>;

/** A numbered slot of the feeder, or the holder for one spool outside it. */
export type SlotAddress = number | 'holder';

/** The list as the page shows it: out of loaded rows, some counts can't be known. */
export type ShownList = Omit<FilamentList, 'used_up_count'> & { used_up_count: number | null };
