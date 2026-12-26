/** Short names for the shapes of the history routes. */
import type { components } from '../../../core/api/generated/api';

type Schemas = components['schemas'];

export type Entry = Schemas['ActivityEventOut'];

/** `by_measured_at` is spelled out until the generated client has it. */
export type UndoState = Entry['undo'] & { by_measured_at?: string | null };

export type Group = Schemas['ActivityGroupOut'];

export type Day = Schemas['ActivityDayOut'];

export type DaysAnswer = Schemas['ActivityDaysOut'];

export type NewAnswer = Schemas['NewActivityOut'];

export type Totals = Schemas['ActivityTotalsOut'];

export type LinkedItem = Schemas['LinkedItemOut'];

export type KnownItem = Schemas['KnownItemOut'];

export type SentencePart = Entry['sentence'][number];

export type UndoPreview = Schemas['UndoPreview'];

export type UndoneEntry = Schemas['UndoneEntry'];

export type ActorType = Schemas['ActorType'];

export type Topic = Schemas['ActivityTopic'];

export type Result = Schemas['ActivityResult'];
