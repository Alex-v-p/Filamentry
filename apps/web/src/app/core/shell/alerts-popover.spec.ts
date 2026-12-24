import { newestAlerts } from './alerts-popover';

type Alert = Parameters<typeof newestAlerts>[0][number];

const alert = (id: string, closedBy: Alert['closed_by'] = null) =>
  ({ id, closed_by: closedBy }) as Alert;

describe('the alerts under the bell', () => {
  it('fills up to three with alerts that closed by themselves, each once', () => {
    const rows = newestAlerts(
      [alert('new')],
      [alert('new', 'problem'), alert('mine', 'owner'), alert('gone', 'problem')],
    );

    expect(rows.map((row) => row.id)).toEqual(['new', 'gone']);
  });
});
