// Wait for the app to be ready before any test runs.
export default async function globalSetup() {
  const base = process.env.BASE_URL ?? 'http://localhost:8000';
  const deadline = Date.now() + 60_000;
  let last = '';
  while (Date.now() < deadline) {
    try {
      const r = await fetch(`${base}/api/health`);
      if (r.ok) return;
      last = `HTTP ${r.status}`;
    } catch (e) {
      last = String(e);
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error(`App not healthy at ${base}/api/health within 60s (${last})`);
}
