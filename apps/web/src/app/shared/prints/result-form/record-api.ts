import { Injectable } from '@angular/core';

import { TypedApi } from '../../../core/api/api-client';
import type { RecordRun } from '../../../core/api/quick-contracts';
import type { AttemptView } from './api-types';

interface RecordPaths {
  '/api/v1/planner/runs/{run_id}/record': {
    post: {
      parameters: { path: { run_id: string }; header: { 'Idempotency-Key': string } };
      requestBody: { content: { 'application/json': RecordRun & { started_at?: string } } };
      responses: { 200: { content: { 'application/json': AttemptView } } };
    };
  };
}

@Injectable({ providedIn: 'root' })
export class RecordApi extends TypedApi<RecordPaths> {}
