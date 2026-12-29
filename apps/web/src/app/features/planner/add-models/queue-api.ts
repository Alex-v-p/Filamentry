import { Injectable } from '@angular/core';

import { TypedApi } from '../../../core/api/api-client';
import type {
  QueueCreate,
  QueueForecast,
  QueueItem,
  QueuePatch,
} from '../../../core/api/quick-contracts';

type Read<T> = {
  parameters: Record<never, never>;
  responses: { 200: { content: { 'application/json': T } } };
};
type Write<T> = Read<QueueItem> & {
  requestBody: { content: { 'application/json': T } };
  parameters: { header: { 'Idempotency-Key': string } };
};

// F1 contracts until the integrated client is generated.
interface QueuePaths {
  '/api/v1/planner/queue': { get: Read<QueueItem[]>; post: Write<QueueCreate> };
  '/api/v1/planner/queue/{item_id}': {
    patch: Write<QueuePatch> & { parameters: { path: { item_id: string } } };
  };
  '/api/v1/planner/queue/forecast': { get: Read<QueueForecast> };
}

@Injectable({ providedIn: 'root' })
export class QueueApi extends TypedApi<QueuePaths> {}
