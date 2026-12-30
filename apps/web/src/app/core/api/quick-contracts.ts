/** Shared view and request types. Grams stay decimal strings. */
import type { components } from './generated/api';

type Schema = components['schemas'];
type WithDefaults<T, Keys extends keyof T> = Omit<T, Keys> & Partial<Pick<T, Keys>>;

export interface Issue {
  code: string;
  field?: string | null;
  row_id?: string | null;
  message: string;
  kind: 'error' | 'warning';
  action?: string | null;
  token?: string | null;
}

export interface QuickWrite {
  basis?: string | null;
  version?: number | null;
  override_tokens?: string[];
}

export interface UndoRef {
  kind: 'printer' | 'planner' | 'filament' | 'activity' | 'batch';
  id: string;
}

export interface QuickResult {
  event_id: string | null;
  undo: UndoRef | null;
  issues: Issue[];
}

export type ResultAction = 'started' | 'good' | 'failed' | 'unknown';
export type UsageLine = WithDefaults<
  Schema['UsageLineRequest'],
  'part_after_unknown' | 'provenance'
> & {
  line_id?: string | null;
};
export type ContentResult = Schema['ContentResultRequest'];
type NullableMaterial<T> = Omit<T, 'material'> & { material: string | null };
type FormLine = Schema['FormLine'];

export type ResultFormFacts = Omit<Schema['ResultFormFacts'], 'lines'> & {
  lines: (Omit<FormLine, 'spool'> & {
    line_id?: string | null;
    spool: NullableMaterial<NonNullable<FormLine['spool']>> | null;
  })[];
  reviews?: StockReview[];
};

export interface ResultPatch extends QuickWrite {
  patch?: boolean;
  corrects?: number | null;
  lines?: UsageLine[] | null;
  contents?: ContentResult[] | null;
}

export type LogPrint = QuickWrite &
  Omit<WithDefaults<Schema['LogAttemptRequest'], 'copies' | 'imported'>, 'lines' | 'contents'> & {
    model_id?: string | null;
    outside_plan?: boolean;
    lines?: UsageLine[] | null;
    contents?: ContentResult[];
  };

export type ConfirmPrint = ResultPatch &
  Omit<WithDefaults<Schema['ConfirmRequest'], 'not_used'>, 'lines' | 'contents'>;

export interface RecordRun extends ResultPatch {
  action: ResultAction;
  attempt_id?: string | null;
}

export type PrintResult = Schema['AttemptView'] & QuickResult;

export interface QueueCreate extends QuickWrite {
  model_id: string;
  part_id?: string | null;
  revision_id?: string | null;
  plate_id?: string | null;
  plate_ids?: string[];
  sets?: number;
  priority?: 'next' | 'normal';
  mode?: 'reuse' | 'another_set';
}

export interface QueuePatch extends QuickWrite {
  version: number;
  operation: 'next' | 'increment' | 'decrement' | 'skip' | 'resume' | 'remove' | 'reuse_pieces';
  piece_ids?: string[] | null;
}

export type QueueItem = Schema['QueueItem'];

export interface ForecastRow {
  pieces?: number | null;
  missing_part_id?: string | null;
  attempt_id?: string | null;
  plate_id?: string | null;
  plate_name?: string | null;
  copy_number?: number | null;
  is_demo?: boolean;
  item_id: string;
  run_id: string | null;
  state: string;
  reasons: string[];
  duration_s: number | null;
  starts_at: string | null;
  estimate_g: string | null;
  reserved_g: string | null;
}

export interface QueueForecast {
  basis: string;
  next_run_id: string | null;
  rows: ForecastRow[];
  ready: number;
  waiting: number;
}

export interface UploadReceipt {
  stored: boolean;
  file_id: string | null;
  entry_id: string | null;
  status: string;
  reason: string | null;
}

export interface DropFinish {
  item_ids: string[];
}

export interface DropUndo {
  basis: string;
}

export interface DropSummary {
  saved: number;
  refused: number;
  pending: number;
  review: number;
}

export interface StockReview {
  review_id: string;
  attempt_id: string;
  settlement_number: number;
  from_spool_id: string | null;
  to_spool_id: string | null;
  grams: string | null;
}

export interface ReviewAnswer extends QuickWrite {
  attempt_id: string;
  settlement_number: number;
  decision: 'move' | 'keep' | 'later' | 'split';
  to_spool_id?: string | null;
  grams?: string | null;
}

export interface ApplyWeighIn extends QuickWrite {
  attempt_id: string;
  version: number;
  basis: string;
}

export interface AppliedWeighIn extends QuickResult {
  used_g: string;
  event_id: string;
}

export type HomeAlerts = Schema['AlertSummary'] & {
  actionable_count: number;
  as_of: string;
};

/** Independent reads. No combined endpoint or requirement to wait for the other requests. */
export interface HomeReads {
  printer: Schema['PrinterPage'];
  forecast: QueueForecast;
  weigh: { spool: NullableMaterial<Schema['SpoolRefOut']> | null };
  uploads: DropSummary;
  alerts: HomeAlerts;
}
