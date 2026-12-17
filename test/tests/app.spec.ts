import { test, expect } from '@playwright/test';
import { DEFAULT_TICKERS, t, cash, gotoApp, trade, parseMoney } from './helpers';

// Tests share one app/DB; cash/positions assertions are relative (before/after), and order is fixed.
test.describe.configure({ mode: 'serial' });

test.describe('fresh start', () => {
  test('default watchlist, $10k cash, prices streaming', async ({ page }) => {
    await gotoApp(page);
    for (const tk of DEFAULT_TICKERS) await expect(t(page, `watchlist-row-${tk}`)).toBeVisible();
    await expect.poll(() => cash(page)).toBeGreaterThan(0);
    await expect(t(page, 'connection-dot')).toHaveAttribute('data-status', 'connected');
    const first = await t(page, 'price-AAPL').innerText();
    await expect.poll(async () => t(page, 'price-AAPL').innerText(), { timeout: 15_000 }).not.toBe(first);
  });

  test('API health and watchlist', async ({ request }) => {
    expect((await request.get('/api/health')).ok()).toBeTruthy();
    const body = await (await request.get('/api/watchlist')).json();
    expect(body.watchlist.length).toBeGreaterThanOrEqual(10);
  });
});

test.describe('watchlist', () => {
  test('add and remove a ticker', async ({ page }) => {
    await gotoApp(page);
    await t(page, 'watchlist-add-input').fill('PYPL');
    await t(page, 'watchlist-add-btn').click();
    await expect(t(page, 'watchlist-row-PYPL')).toBeVisible();
    await t(page, 'watchlist-remove-PYPL').click();
    await expect(t(page, 'watchlist-row-PYPL')).toHaveCount(0);
  });

  test('clicking a ticker selects it in the main chart', async ({ page }) => {
    await gotoApp(page);
    await t(page, 'watchlist-row-MSFT').click();
    await expect(t(page, 'main-chart')).toBeVisible();
  });
});

test.describe('trading', () => {
  test('buy then sell', async ({ page }) => {
    await gotoApp(page);
    await expect.poll(() => cash(page)).toBeGreaterThan(0);
    const before = await cash(page);

    await trade(page, 'NVDA', 2, 'buy');
    await expect(t(page, 'position-row-NVDA')).toBeVisible();
    await expect.poll(() => cash(page)).toBeLessThan(before);
    const afterBuy = await cash(page);

    await trade(page, 'NVDA', 1, 'sell');
    await expect.poll(() => cash(page)).toBeGreaterThan(afterBuy);
    await expect(t(page, 'position-row-NVDA')).toBeVisible();

    await trade(page, 'NVDA', 1, 'sell');
    await expect(t(page, 'position-row-NVDA')).toHaveCount(0);
  });

  test('insufficient cash and shares are rejected', async ({ page, request }) => {
    let r = await request.post('/api/portfolio/trade', { data: { ticker: 'AAPL', quantity: 1000000, side: 'buy' } });
    expect(r.status()).toBe(400);
    expect((await r.json()).error).toBe('insufficient_cash');
    r = await request.post('/api/portfolio/trade', { data: { ticker: 'AAPL', quantity: 1000000, side: 'sell' } });
    expect(r.status()).toBe(400);
    expect((await r.json()).error).toBe('insufficient_shares');
    r = await request.post('/api/portfolio/trade', { data: { ticker: 'AAPL', quantity: 0, side: 'buy' } });
    expect(r.status()).toBe(400);
    expect((await r.json()).error).toBe('validation_error');
  });

  test('UI shows error on oversized buy', async ({ page }) => {
    await gotoApp(page);
    await trade(page, 'AAPL', 1000000, 'buy');
    await expect(t(page, 'trade-error')).toBeVisible();
  });
});

test.describe('portfolio visualisation', () => {
  test('heatmap and P&L chart render with data', async ({ page, request }) => {
    await request.post('/api/portfolio/trade', { data: { ticker: 'MSFT', quantity: 1, side: 'buy' } });
    await gotoApp(page);
    await expect(t(page, 'heatmap')).toBeVisible();
    await expect(t(page, 'pnl-chart')).toBeVisible();
    await expect(t(page, 'heatmap').locator('svg, canvas, .recharts-wrapper').first()).toBeVisible();
    await expect(t(page, 'pnl-chart').locator('path.recharts-line-curve, svg path').first()).toBeAttached();
    const h = await (await request.get('/api/portfolio/history')).json();
    expect(h.snapshots.length).toBeGreaterThanOrEqual(2);
    await expect(t(page, 'positions')).toBeVisible();
  });
});

test.describe('heatmap colours and P&L chart points', () => {
  test('cell data-pnl and fill match position P&L sign', async ({ page, request }) => {
    for (const tk of ['AAPL', 'TSLA', 'JPM'])
      await request.post('/api/portfolio/trade', { data: { ticker: tk, quantity: 3, side: 'buy' } });
    await gotoApp(page);
    const pf = await (await request.get('/api/portfolio')).json();
    expect(pf.positions.length).toBeGreaterThanOrEqual(3);
    // Let prices move so we are likely to see both signs; assert consistency either way.
    await page.waitForTimeout(3000);
    for (const p of pf.positions) {
      const cell = t(page, `heatmap-cell-${p.ticker}`);
      await expect(cell).toBeVisible();
      const pnlAttr = await cell.getAttribute('data-pnl');
      const fill = (await cell.locator('rect').getAttribute('fill')) ?? '';
      const [r, g] = fill.match(/\d+/g)!.map(Number);
      // attribute and colour must agree with each other
      if (pnlAttr === 'profit') { expect(g).toBeGreaterThan(r); } else { expect(pnlAttr).toBe('loss'); expect(r).toBeGreaterThan(g); }
      // and with the sign of the displayed position P&L
      const txt = await t(page, `position-pnl-${p.ticker}`).innerText();
      const neg = /-/.test(txt);
      if (neg) expect(pnlAttr).toBe('loss');
      else if (/[1-9]/.test(txt)) expect(pnlAttr).toBe('profit');
    }
  });

  test('pnl-chart data-points >= 1 and grows after a trade', async ({ page }) => {
    await gotoApp(page);
    const pts = async () => Number(await t(page, 'pnl-chart').getAttribute('data-points'));
    await expect.poll(pts).toBeGreaterThanOrEqual(1);
    const before = await pts();
    await trade(page, 'V', 1, 'buy');
    await expect.poll(pts, { timeout: 15_000 }).toBeGreaterThan(before);
  });
});

test.describe('AI chat (mock)', () => {
  test('plain reply', async ({ page }) => {
    await gotoApp(page);
    await t(page, 'chat-input').fill('hello there');
    await t(page, 'chat-send').click();
    await expect(page.locator('[data-testid=chat-message][data-role=assistant]').last()).toContainText("I'm FinAlly");
  });

  test('buy via chat shows inline trade and updates cash', async ({ page }) => {
    await gotoApp(page);
    await expect.poll(() => cash(page)).toBeGreaterThan(0);
    const before = await cash(page);
    await t(page, 'chat-input').fill('please buy some');
    await t(page, 'chat-send').click();
    await expect(page.locator('[data-testid=chat-message][data-role=assistant]').last()).toContainText('Mock: bought 1 AAPL');
    await expect(page.locator('[data-testid=chat-action][data-status=executed]').first()).toBeVisible();
    await expect.poll(() => cash(page)).toBeLessThan(before);
  });

  test('add ticker via chat', async ({ page }) => {
    await gotoApp(page);
    await t(page, 'chat-input').fill('add ZM');
    await t(page, 'chat-send').click();
    await expect(t(page, 'watchlist-row-ZM')).toBeVisible();
  });

  test('chat API shape', async ({ request }) => {
    const r = await request.post('/api/chat', { data: { message: 'sell' } });
    const b = await r.json();
    expect(b).toHaveProperty('message');
    expect(Array.isArray(b.trades)).toBeTruthy();
  });
});

test.describe('SSE resilience', () => {
  test('reconnects after the stream is blocked then restored', async ({ page }) => {
    // Block the SSE endpoint so the client cannot connect, then restore it.
    await page.route('**/api/stream/prices', (r) => r.abort());
    await page.goto('/');
    await expect(t(page, 'connection-dot')).not.toHaveAttribute('data-status', 'connected');
    await page.unroute('**/api/stream/prices');
    await expect(t(page, 'connection-dot')).toHaveAttribute('data-status', 'connected', { timeout: 30_000 });
    const p = await t(page, 'price-AAPL').innerText();
    await expect.poll(async () => t(page, 'price-AAPL').innerText(), { timeout: 15_000 }).not.toBe(p);
  });

  test('SSE endpoint emits well-formed events', async ({ page }) => {
    await page.goto('/api/health');
    const ev = await page.evaluate(() => new Promise<any>((res, rej) => {
      const es = new EventSource('/api/stream/prices');
      es.onmessage = (m) => { es.close(); res(JSON.parse(m.data)); };
      setTimeout(() => rej(new Error('timeout')), 10000);
    }));
    for (const k of ['ticker', 'price', 'previous_price', 'reference_price', 'change_pct', 'direction', 'timestamp'])
      expect(ev).toHaveProperty(k);
  });
});
