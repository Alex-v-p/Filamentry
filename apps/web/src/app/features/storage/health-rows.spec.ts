import { Health, healthRows } from './health-rows';

const NOW = Date.parse('2026-01-15T18:00:00+01:00');

const HEALTH: Health = {
  checked_at: '2026-01-15T18:00:00+01:00',
  version: '0.1.0',
  worker: { state: 'working', stopped_at: null, not_done: [], waiting_jobs: 0 },
  offline_folders: [],
  printer: { state: 'working', since: null, paused_until: null },
  ai: { state: 'working', since: null, paused_until: null },
  is_all_well: true,
};

function row(health: Health, name: string) {
  return healthRows(health, { source: 'demo', nowMs: NOW }).find((found) => found.name === name)!;
}

describe('system health', () => {
  it('has six rows, all working', () => {
    const rows = healthRows(HEALTH, { source: 'demo', nowMs: NOW, folderCount: 1 });

    expect(rows.map((found) => found.words)).toEqual(Array(6).fill('Working'));
    expect(rows.map((found) => found.name)).toEqual([
      'Filamentry',
      'Background work',
      'Database',
      'Watched folders',
      'Printer connection',
      'AI',
    ]);
  });

  it('says that a stopped worker watches no printer, and nowhere that all else works', () => {
    const stopped: Health = {
      ...HEALTH,
      worker: {
        state: 'stopped',
        stopped_at: '2026-01-15T17:58:00+01:00',
        not_done: ['printer', 'files', 'ai'],
        waiting_jobs: 0,
      },
      is_all_well: false,
    };
    const work = row(stopped, 'Background work');

    expect(work.words).toBe('Stopped');
    expect(work.kind).toBe('bad');
    expect(work.detail).toBe(
      'Stopped at 17:58. Nobody watches the printer: no new status, prints or alerts. ' +
        'New files wait. AI waits. Restart Filamentry on the server.',
    );
    expect(JSON.stringify(healthRows(stopped, { nowMs: NOW }))).not.toContain('Everything');
  });

  it('keeps a part that is off by choice grey', () => {
    const off: Health = {
      ...HEALTH,
      printer: { state: 'off', since: null, paused_until: null },
      ai: { state: 'off', since: null, paused_until: null },
    };

    expect(row(off, 'Printer connection')).toMatchObject({ kind: 'none', words: 'Off' });
    expect(row(off, 'AI')).toMatchObject({ kind: 'none', words: 'Off' });
  });

  it('distinguishes no watched folder from an unavailable count', () => {
    const [empty, unknown] = [0, undefined].map((folderCount) =>
      healthRows(HEALTH, { nowMs: NOW, folderCount }).find(
        (found) => found.name === 'Watched folders',
      ),
    );

    expect(empty).toMatchObject({ kind: 'none', words: 'No watched folder' });
    expect(unknown).toMatchObject({ kind: 'warn', words: 'Unknown' });
  });

  it('counts the folders that are offline', () => {
    const offline: Health = {
      ...HEALTH,
      offline_folders: [{ name: 'Workshop PC', since: '2026-01-15T16:42:00+01:00' }],
    };

    expect(row(offline, 'Watched folders')).toMatchObject({
      kind: 'warn',
      words: '1 offline',
      detail: 'Workshop PC is offline since 16:42.',
    });
  });

  it('never shows an unknown part as working', () => {
    const unknown: Health = {
      ...HEALTH,
      worker: { state: 'unknown', stopped_at: null, not_done: [], waiting_jobs: 0 },
      printer: { state: 'unknown', since: null, paused_until: null },
      ai: { state: 'no_answer', since: null, paused_until: null },
    };

    expect(row(unknown, 'Background work').words).toBe('Unknown');
    expect(row(unknown, 'Printer connection').words).toBe('Unknown');
    expect(row(unknown, 'AI').words).toBe('No answer');
  });
});
