import assert from 'node:assert/strict';
import { mkdir, readFile } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { chromium } from 'playwright';

const url = process.env.APP_URL || 'http://127.0.0.1:5173';
const root = fileURLToPath(new URL('../../', import.meta.url));
const python = process.env.PYTHON || path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
execFileSync(python, ['evaluation/generate.py'], { cwd: root, stdio: 'pipe' });
const sample = path.join(root, 'data/evaluation/eval_finance.pdf');
const channel = process.env.BROWSER_CHANNEL || (process.platform === 'win32' ? 'msedge' : undefined);
const browser = await chromium.launch({ channel, headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errors = [];
page.on('pageerror', error => errors.push(error.message));
try {
  const upload = await page.request.post(`${url}/api/documents`, {
    multipart: { file: { name: 'eval_finance.pdf', mimeType: 'application/pdf', buffer: await readFile(sample) } },
  });
  assert.ok(upload.ok(), 'The generated finance PDF must upload successfully');
  let finance = await upload.json();
  const deadline = Date.now() + 600000;
  while (finance.index_status !== 'ready' && Date.now() < deadline) {
    assert.notEqual(finance.status, 'failed', finance.error);
    assert.notEqual(finance.index_status, 'failed', finance.index_error);
    await page.waitForTimeout(500);
    finance = await (await page.request.get(`${url}/api/documents/${finance.doc_id}`)).json();
  }
  assert.equal(finance.index_status, 'ready', 'PDF ingestion and indexing must finish');
  await page.goto(url);
  await page.getByRole('heading', { name: 'Document Intelligence', exact: true }).waitFor();
  const docs = await (await page.request.get(`${url}/api/documents`)).json();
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
  await page.getByLabel('Upload PDF').setInputFiles(sample);
  await page.getByText('This PDF is already in your documents.', { exact: true }).waitFor();
  const actual = await (await page.request.get(`${url}/api/documents`)).json();
  assert.equal(actual.length, docs.length);
  const screenshots = path.join(root, 'tmp/validation');
  await mkdir(screenshots, { recursive: true });
  await page.screenshot({ path: path.join(screenshots, 'frontend-desktop.png'), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.screenshot({ path: path.join(screenshots, 'frontend-mobile.png'), fullPage: true });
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
