import { button, element, http, open, setUpResultForm, settle } from './result-form-testing';

setUpResultForm();

it('Log a print, 1 open + 1 blank Save, explains the name at the input and action', async () => {
  await open({ use: 'log' });
  button('Save print').click();
  await settle();

  const name = element.querySelector<HTMLInputElement>('[data-printed-name]')!;
  const summary = element.querySelector('app-submit-summary')!;

  http.expectNone('/api/v1/printer/attempts');
  expect(document.activeElement).toBe(name);
  expect(name.getAttribute('aria-invalid')).toBe('true');
  expect(document.getElementById(name.getAttribute('aria-describedby')!)?.textContent).toContain(
    'Give the print a name.',
  );
  expect(summary.textContent).toContain('Give the print a name.');
  name.value = 'Clip';
  name.dispatchEvent(new Event('input', { bubbles: true }));
  await settle();
  expect(summary.querySelector('button')).toBeNull();
  expect(name.hasAttribute('aria-invalid')).toBe(false);
  expect(name.value).toBe('Clip');
});

it('1 open + 1 Save shows every missing field and keeps unreadable grams through correction', async () => {
  await open({ use: 'log' });
  const grams = element.querySelector<HTMLInputElement>('[data-grams]')!;
  grams.value = '12,,5';
  grams.dispatchEvent(new Event('input', { bubbles: true }));
  await settle();
  button('Save print').click();
  await settle();

  const summary = element.querySelector('app-submit-summary')!;
  expect(summary.querySelectorAll('button')).toHaveLength(2);
  summary.querySelectorAll('button')[1].click();
  await settle();
  expect(document.activeElement).toBe(grams);
  expect(grams.value).toBe('12,,5');
  expect(grams.getAttribute('aria-invalid')).toBe('true');
  expect(grams.getAttribute('aria-describedby')).toContain('result-grams-0-help');
  http.expectNone('/api/v1/printer/attempts');
});
