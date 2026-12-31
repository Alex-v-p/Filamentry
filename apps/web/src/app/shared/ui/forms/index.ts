/** The fields, pickers and form behaviour of the app (docs/design/D0.md: P1, P6, P7, P18). */

export { CheckboxField } from './fields/checkbox-field';
export { CheckGroupField, RadioField, SegmentedField, type Choice } from './fields/choice-field';
export { ColourField } from './fields/colour-field';
export { ColourSwatch } from './fields/colour-swatch';
export { DateField } from './fields/date-field';
export { DateRangeFilter } from './fields/date-range-filter';
export {
  DateTimeFields,
  dayAndTimeRules,
  existingTimeRule,
  type DayAndTime,
} from './fields/date-time-fields';
export { DurationField } from './fields/duration-field';
export type { FieldMistake } from './fields/field-base';
export { ErrorText } from './fields/field-frame';
export { GramsField } from './fields/grams-field';
export { HoursField } from './fields/hours-field';
export { injectLocalNow } from './fields/local-now';
export { SearchField } from './fields/search-field';
export { SelectField } from './fields/select-field';
export { StepperField } from './fields/stepper-field';
export { SwitchField } from './fields/switch-field';
export { TextAreaField } from './fields/text-area-field';
export { TextField } from './fields/text-field';
export { TimeField } from './fields/time-field';

export { askConflictsInDialog } from './form/conflict-dialog';
export {
  ChangedElsewhereNote,
  ConflictChoice,
  ConflictValues,
  RecordGone,
} from './form/conflict-views';
export { createEditForm, type EditForm } from './form/edit-form';
export { EditFormDirective } from './form/edit-form-directive';
export type {
  AnyEditForm,
  CurrentRecord,
  EditFormOptions,
  FieldRefusals,
  LoadedRecord,
  SaveOutcome,
  SaveRequest,
} from './form/edit-form-types';
export { MistakeSummary, SaveProblem, SaveStatusText } from './form/form-messages';
export { createImmediateSave, type ImmediateSave } from './form/immediate-save';
export type { FieldDescription, FieldDescriptions } from './form/merge';

export { FORM_SURFACES } from './pickers/form-surfaces';

export type { FilamentColour } from './values/colour';
export { dayRangeText, dayText, type DayRange } from './values/date-text';
export { gramsText, parseGrams, sameGrams } from './values/grams-text';
export { EVERY_DAY, WHOLE_DAY, hoursOnDay, type HoursGroup, type HoursRow } from './values/hours';
export {
  localMoment,
  resolveLocalTime,
  type LocalDay,
  type LocalMoment,
  type LocalTime,
  type ResolvedTime,
} from './values/local-time';
export { lengthRule, nameRule, requiredRule } from './values/text-rules';

export {
  SubmitFeedback,
  fieldKey,
  type SubmitIssue,
  type SubmitOptions,
} from './form/submit-feedback';
export { SubmitFeedbackDirective } from './form/submit-feedback-directive';
export { SubmitFieldDirective } from './form/submit-field-directive';
export { SubmitSummary } from './form/submit-summary';
