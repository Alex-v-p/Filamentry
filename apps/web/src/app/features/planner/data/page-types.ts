/** The shapes of the planner page as the server sends them. Unknown is null, never 0. */
import type { components } from '../../../core/api/generated/api';

type Schemas = components['schemas'];

export type PageView = Schemas['PageView'];

export type HeadlineView = Schemas['HeadlineView'];

export type PanelView = Schemas['PanelView'];

export type PlateView = Schemas['PlateView'];

export type DayView = Schemas['DayView'];

export type VisitView = Schemas['VisitView'];

export type AcceptedRow = Schemas['AcceptedRowView'];

export type PlatesView = Schemas['PlatesView'];

export type PlanSpool = Schemas['PlanSpoolView'];

export type HoursSettings = Schemas['SettingsView'];

export type CalculationView = Schemas['CalculationView'];

export type CauseCode = Schemas['CauseCode'];
