/** Short names for what a slot change asks and gets from the API. */
import type { components } from '../../../core/api/generated/api';
import type { QuickWrite } from '../../../core/api/quick-contracts';

type Schemas = components['schemas'];

export type SlotChangeRequest = Schemas['SlotChangeRequest'] & QuickWrite;

export type SlotPreview = Schemas['SlotPreview'];

export type SlotChanged = Schemas['SlotChanged'];

export type ChangedPrint = Schemas['ChangedPrint'];

export type ConfirmedPrint = Schemas['ConfirmedPrint'] & { provenance?: string | null };

export type LateSwapResult = Schemas['LateSwapResult'];

export type SlotContent = Schemas['SlotContent'];
