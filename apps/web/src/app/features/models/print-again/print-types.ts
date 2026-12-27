import type { components } from '../../../core/api/generated/api';

type Schemas = components['schemas'];

export type PrintAgain = Schemas['PrintAgain'];
export type PrintWish = Schemas['PrintWish'];
export type LineWish = Schemas['LineWish'];
export type PrintPlate = Schemas['PrintPlate'];
export type CheckedLine = Schemas['CheckedLine'];
export type SpoolOption = Schemas['SpoolOption'];
export type SpoolRef = CheckedLine['spools'][number]['spool'];
export type SmallestChange = Schemas['SmallestChange'];
export type FilamentQuestion = Schemas['FilamentQuestion'];
export type Need = Schemas['Need'];
export type SinceFact = Schemas['SinceFact'];
export type PlanTimes = Schemas['PlanTimes'];
export type FileToPrint = Schemas['FileToPrint'];
export type SliceNote = Schemas['SliceNote'];
export type FigureSet = Schemas['FigureSetOut'];
