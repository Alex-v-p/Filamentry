import { Observable, of, throwError } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import { SaveRequest } from './edit-form-types';
import { ALREADY_ADDED, SaveAttempt, SaveRun } from './save-run';

interface Values {
  name: string;
  notes: string;
}

interface Spool {
  id: number;
  values: Values;
  version: number;
}

const EMPTY_SPOOL: Values = { name: '', notes: '' };

function problem(code: string, status = 409): ApiProblem {
  const kind = status === 0 ? 'unreachable' : 'problem';

  return new ApiProblem({ kind, status, code, detail: '' });
}

/** Spools with versions and idempotency keys, as `run_once` of the API handles them. */
function createServer() {
  const answers = new Map<string, { body: string; spool: Spool }>();

  const server = {
    spools: [] as Spool[],

    /** How the next requests go: the answer gets lost, or the request itself. */
    network: [] as ('answer lost' | 'request lost')[],

    handle(request: SaveRequest<Values>, id: number | null): Observable<Spool> {
      const trouble = server.network.shift();

      if (trouble === 'request lost') {
        return throwError(() => problem('unreachable', 0));
      }

      const answer = server.once(request, id);

      return trouble ? throwError(() => problem('unreachable', 0)) : answer;
    },

    once(request: SaveRequest<Values>, id: number | null): Observable<Spool> {
      const { idempotencyKey, changes, version, values } = request;
      const body = JSON.stringify([id, changes, version]);
      const known = answers.get(idempotencyKey);

      if (known) {
        return known.body === body
          ? of(known.spool)
          : throwError(() => problem('idempotency_key_reused'));
      }

      const current = server.spools.find((spool) => spool.id === id);

      if (current && current.version !== version) {
        return throwError(() => problem('changed_elsewhere'));
      }

      const spool: Spool = current
        ? { id: current.id, values: { ...current.values, ...changes }, version: version! + 1 }
        : { id: server.spools.length + 1, values, version: 1 };

      server.spools = [...server.spools.filter((other) => other.id !== spool.id), spool];
      answers.set(idempotencyKey, { body, spool });

      return of(spool);
    },
  };

  return server;
}

function attempt(values: Partial<Values>, record?: Spool): SaveAttempt<Values> {
  const base = record?.values ?? EMPTY_SPOOL;

  return { values: { ...base, ...values }, base, version: record?.version ?? null, notUsed: null };
}

function setup({ canChangeAdded = true, id = null as number | null } = {}) {
  const server = createServer();

  const run = new SaveRun<Values, Spool>({
    fields: {
      name: { label: 'Name', noun: 'the name' },
      notes: { label: 'Notes', noun: 'the notes' },
    },
    send: (request) => server.handle(request, id),
    sendToAdded: canChangeAdded ? (added, request) => server.handle(request, added.id) : undefined,
    readCurrent: () => of({ ...server.spools.find((spool) => spool.id === id)!, changedAt: null }),
    readSaved: (spool) => spool,
  });

  return { server, run };
}

describe('SaveRun', () => {
  it('adds one spool when the answer got lost and the name was corrected since', async () => {
    const { server, run } = setup();

    server.network = ['answer lost'];
    expect(await run.run(attempt({ name: 'Blakc E' }))).toMatchObject({ kind: 'failed' });
    expect(await run.run(attempt({ name: 'Black E' }))).toMatchObject({ kind: 'saved' });

    expect(server.spools).toEqual([{ id: 1, values: { name: 'Black E', notes: '' }, version: 2 }]);
  });

  it('finds the try that was saved among several without an answer', async () => {
    const { server, run } = setup();

    server.network = ['request lost', 'answer lost', 'request lost'];
    await run.run(attempt({ name: 'A' }));
    await run.run(attempt({ name: 'B' }));
    await run.run(attempt({ name: 'C' }));
    expect(await run.run(attempt({ name: 'D' }))).toMatchObject({ kind: 'saved' });

    expect(server.spools).toMatchObject([{ values: { name: 'D' } }]);
  });

  it('still knows the added spool when saving the correction fails too', async () => {
    const { server, run } = setup();

    // The last one is the correction, after the refusal and the repeated first try.
    server.network = ['answer lost', undefined as never, undefined as never, 'answer lost'];
    await run.run(attempt({ name: 'A' }));
    expect(await run.run(attempt({ name: 'B' }))).toMatchObject({ kind: 'failed' });
    expect(await run.run(attempt({ name: 'C' }))).toMatchObject({ kind: 'saved' });

    expect(server.spools).toMatchObject([{ id: 1, values: { name: 'C' } }]);
  });

  it('says that it was already added when the page cannot change it', async () => {
    const { server, run } = setup({ canChangeAdded: false });

    server.network = ['answer lost'];
    await run.run(attempt({ name: 'A' }));

    for (const name of ['B', 'C']) {
      expect(await run.run(attempt({ name }))).toMatchObject({ problem: { code: ALREADY_ADDED } });
    }

    expect(await run.run(attempt({ name: 'A' }))).toMatchObject({ kind: 'saved' });
    expect(server.spools).toHaveLength(1);
  });

  it('adds the corrected spool when the first request never arrived', async () => {
    const { server, run } = setup({ canChangeAdded: false });

    server.network = ['request lost'];
    await run.run(attempt({ name: 'A' }));
    expect(await run.run(attempt({ name: 'B' }))).toMatchObject({ kind: 'saved' });

    expect(server.spools).toMatchObject([{ values: { name: 'B' }, version: 1 }]);
  });

  it('starts a new spool after a success, or when starting over', async () => {
    const { server, run } = setup();

    await run.run(attempt({ name: 'A' }));
    server.network = ['answer lost'];
    await run.run(attempt({ name: 'A' }));
    run.startOver();
    await run.run(attempt({ name: 'B' }));

    expect(server.spools).toHaveLength(3);
  });

  it('goes on from its own change without an answer, and asks nothing', async () => {
    const { server, run } = setup({ id: 1 });
    const record: Spool = { id: 1, values: { name: 'Black E', notes: '' }, version: 1 };

    server.spools = [record];
    server.network = ['answer lost'];
    await run.run(attempt({ name: 'First' }, record));
    expect(await run.run(attempt({ name: 'Second' }, record))).toMatchObject({ kind: 'saved' });

    expect(server.spools).toMatchObject([{ values: { name: 'Second' }, version: 3 }]);
  });
});
