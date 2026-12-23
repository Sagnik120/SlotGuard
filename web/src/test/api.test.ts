import { ApiError, request, setAdmissionHandler, setToken } from '../lib/api';

type Call = { url: string; init: RequestInit };

function mockFetch(responses: Response[]) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return responses.shift()!;
  }));
  return calls;
}
const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json', ...headers } });
const hdr = (c: Call, k: string) => (c.init.headers as Record<string, string>)[k];

describe('api client', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout'] });
    setToken('tok');
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    setAdmissionHandler(null);
  });

  it('retries 429 with the SAME idempotency key, then succeeds', async () => {
    const calls = mockFetch([
      json(429, { error: { code: 'TOO_BUSY', message: 'busy' } }, { 'Retry-After': '1' }),
      json(201, { id: 7 }, { 'X-Strategy': 'constraint', 'X-Booking-Table': 'bookings' }),
    ]);
    const p = request<{ id: number }>('/api/v1/bookings', { body: { a: 1 }, idem: 'key-1' });
    await vi.advanceTimersByTimeAsync(1000);
    const { data, meta } = await p;
    expect(data.id).toBe(7);
    expect(meta.attempts).toBe(2);
    expect(meta.strategy).toBe('constraint');
    expect(calls.map((c) => hdr(c, 'Idempotency-Key'))).toEqual(['key-1', 'key-1']);
    expect(hdr(calls[0], 'Authorization')).toBe('Bearer tok');
  });

  it('surfaces the error envelope as ApiError', async () => {
    mockFetch([json(409, { error: { code: 'SLOT_TAKEN', message: 'taken', request_id: 'r1', details: { caught_by: 'database' } } }, { 'X-Request-ID': 'r1' })]);
    const err = await request('/api/v1/bookings', { body: {}, idem: 'k' }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.code).toBe('SLOT_TAKEN');
    expect(err.details.caught_by).toBe('database');
    expect(err.requestId).toBe('r1');
  });

  it('joins the waiting room on ADMISSION_REQUIRED and retries with the token', async () => {
    const calls = mockFetch([json(403, { error: { code: 'ADMISSION_REQUIRED', message: 'queue' } }), json(201, { id: 1 })]);
    setAdmissionHandler(async () => 'adm-token');
    const { data } = await request<{ id: number }>('/api/v1/bookings', { body: {}, idem: 'k' });
    expect(data.id).toBe(1);
    expect(hdr(calls[1], 'X-Admission-Token')).toBe('adm-token');
    expect(hdr(calls[1], 'Idempotency-Key')).toBe('k');
  });
});
