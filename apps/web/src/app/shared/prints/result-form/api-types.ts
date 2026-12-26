/** Short names for what the result form asks and gets from the API. */
import type { components } from '../../../core/api/generated/api';

type Schemas = components['schemas'];

export type AttemptView = Schemas['AttemptView'];

export type ResultFormFacts = Schemas['ResultFormFacts'];

export type FormLine = Schemas['FormLine'];

export type WeighingQuestion = Schemas['WeighingQuestion'];

export type PartLine = Schemas['PartLine'];

export type SavedResult = Schemas['SavedResult'];

export type UsageLineView = Schemas['UsageLineView'];

export type ResultEffect = Schemas['ResultEffect'];

export type SpoolEffect = Schemas['SpoolEffect'];

export type ConfirmRequest = Schemas['ConfirmRequest'];

export type LogAttemptRequest = Schemas['LogAttemptRequest'];

export type UsageLineRequest = Schemas['UsageLineRequest'];

export type ContentResultRequest = Schemas['ContentResultRequest'];

export type SpoolRef = Schemas['filamentry__printer__result_contracts__SpoolRef'];

export type OwnerResult = Schemas['OwnerResult'];

export type FitResult = Schemas['FitResult'];

export type Provenance = Schemas['Provenance'];
