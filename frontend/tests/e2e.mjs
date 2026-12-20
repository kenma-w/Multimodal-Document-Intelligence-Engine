import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { chromium } from 'playwright';

const url = process.env.APP_URL || 'http://127.0.0.1:5173';
const browser = await chromium.launch({ channel: 'msedge', headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errors = [];
page.on('pageerror', error => errors.push(error.message));
try {
  await page.goto(url);
  await page.getByRole('heading', { name: 'Document Intelligence', exact: true }).waitFor();
  const docs = await (await page.request.get(`${url}/api/documents`)).json();
  const finance = docs.find(doc => doc.name === 'finance.pdf' && doc.index_status === 'ready');
  assert.ok(finance, 'Upload a ready finance.pdf sample before running the live UI test');
  await page.getByLabel('Current document').selectOption(finance.doc_id);
  await page.getByLabel('What would you like to know?').fill('What is the profit in 2025, calculated as revenue minus operating expenses?');
  await page.getByRole('button', { name: 'Ask question' }).click();
  await page.getByText('Supported by document', { exact: true }).waitFor({ timeout: 300000 });
  assert.match(await page.locator('.answer-text').first().innerText(), /40/);
  await page.getByRole('button', { name: 'Page 2', exact: true }).click();
  assert.equal(await page.getByLabel('Page number').inputValue(), '2');
  await page.getByLabel('Highlighted evidence region').waitFor();
  await page.getByRole('button', { name: 'Clear highlight' }).click();
  assert.equal(await page.locator('.highlight').count(), 0);
  await page.getByRole('button', { name: 'Previous page' }).click();
  assert.equal(await page.getByLabel('Page number').inputValue(), '1');
  await page.getByLabel('Upload PDF').setInputFiles('../tmp/validation/finance.pdf');
  await page.getByText('This PDF is already in your documents.', { exact: true }).waitFor();
  const actual = await (await page.request.get(`${url}/api/documents`)).json();
  assert.equal(actual.length, docs.length);
  await mkdir('../tmp/validation', { recursive: true });
  await page.screenshot({ path: '../tmp/validation/frontend-desktop.png', fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.screenshot({ path: '../tmp/validation/frontend-mobile.png', fullPage: true });
  assert.deepEqual(errors, []);
  // Exercise the empty and disconnected states without changing saved documents.
  await page.route('**/api/documents', route => route.fulfill({ json: [] }));
  await page.reload();
  await page.getByRole('heading', { name: 'Your document, in view' }).waitFor();
  assert.ok(await page.getByRole('button', { name: 'Ask question' }).isDisabled());
  await page.unroute('**/api/documents');
  await page.route('**/api/documents', route => route.abort());
  await page.reload();
  await page.getByRole('alert').waitFor();
  console.log('Passed: real answer, source navigation/highlight, page navigation, duplicate upload, mobile layout, empty state, network error, no browser exceptions.');
} finally {
  await browser.close();
}
