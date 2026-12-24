/** Short names for what the API of the Filament pages answers. */
import type { components, paths } from '../../../core/api/generated/api';

type Schemas = components['schemas'];

export type AmountOut = Schemas['AmountOut'];

export type FilamentList = Schemas['FilamentList'];

export type FilamentSlots = Schemas['FilamentSlots'];

export type LastWeighing = Schemas['LastWeighing'];

export type ObstacleOut = Schemas['ObstacleOut'];

export type SlotOut = Schemas['filamentry__filament__schemas_slots__SlotOut'];

export type SpoolRef = Schemas['SpoolRefOut'];

export type WeighResult = Schemas['WeighResult'];

/** The filters and the order of the list, as the server takes them. */
export type FilamentView = NonNullable<paths['/api/v1/filament']['get']['parameters']['query']>;

/** A numbered slot of the feeder, or the holder for one spool outside it. */
export type SlotAddress = number | 'holder';

/** The list as the page shows it: out of loaded rows, some counts can't be known. */
export type ShownList = Omit<FilamentList, 'used_up_count'> & { used_up_count: number | null };
