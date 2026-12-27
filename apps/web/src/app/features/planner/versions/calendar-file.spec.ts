import { fileName, withReminder } from './calendar-file';

const FILE = 'BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Swap\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n';

describe('the calendar file', () => {
  it('gets the reminder of this device in every entry', () => {
    const twice = withReminder(FILE + FILE, 30);

    expect(twice.match(/TRIGGER:-PT30M\r\nEND:VALARM\r\nEND:VEVENT/g)).toHaveLength(2);
  });

  it('is the server’s own without a reminder', () => {
    expect(withReminder(FILE, 0)).toBe(FILE);
  });

  it('takes the name of the server', () => {
    expect(fileName('attachment; filename="nas-visits.ics"')).toBe('nas-visits.ics');
    expect(fileName(null)).toBe('plan-visits.ics');
  });
});
