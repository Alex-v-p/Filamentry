import type { components } from '../../../core/api/generated/api';

type Schemas = components['schemas'];

export type PrinterPageData = Schemas['PrinterPage'];

export type PrinterData = Schemas['PrinterView'];

export type PrintData = Schemas['AttemptView'];

export type AlertData = Schemas['AlertView'];

export type StretchData = Schemas['StretchView'];

export type ConnectionData = Schemas['ConnectionDetails'];

export type PrintRowData = Schemas['PrintRow'];

export type SlotData = Schemas['filamentry__filament__schemas_slots__SlotOut'];
