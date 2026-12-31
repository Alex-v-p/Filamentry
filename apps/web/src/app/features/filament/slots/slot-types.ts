/** Short names for what a slot change asks and gets from the API. */
import type { components } from '../../../core/api/generated/api';

type Schemas = components['schemas'];

export type SlotChangeRequest = Schemas['SlotChangeRequest'];

export type SlotPreview = Schemas['SlotPreview'];

export type SlotChanged = Schemas['SlotChanged'];

export type ChangedPrint = Schemas['ChangedPrint'];

export type ConfirmedPrint = Schemas['ConfirmedPrint'];

export type LateSwapResult = Schemas['LateSwapResult'];

export type ReviewAnswer = Schemas['ReviewAnswer'];

export type SlotReview = Schemas['SlotReviewOut'] & {
  slot_event_id?: string;
  started_at?: string | null;
};

export type SlotContent = Schemas['SlotContent'];
