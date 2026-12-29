/** Short names for what weighing asks and gets from the API. */
import type { components } from '../../../core/api/generated/api';
import type { QuickWrite } from '../../../core/api/quick-contracts';

type Schemas = components['schemas'];

export type WeighRequest = Schemas['WeighRequest'] &
  QuickWrite & { weight_only: true; retain_uncounted: true };

export type WeighPreview = Schemas['WeighPreview'];

export type WeighQuestion = Schemas['WeighQuestion'];

export type WeighedWhen = Schemas['WeighedWhen'];

export type PrintInQuestion = Schemas['PrintInQuestion'];

export type HoldOut = Schemas['HoldOut'];

export type SpoolView = Schemas['SpoolView'];

export type SpoolPageData = Schemas['SpoolPage'];
