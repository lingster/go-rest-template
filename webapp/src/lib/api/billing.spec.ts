import { describe, expect, it, vi } from 'vitest';
import { createApiClient } from './client.ts';

// billing.ts binds the shared client from http.ts, so mock that module with a client on a fake fetch.
const fetchMock = vi.fn();
vi.mock('./http.ts', () => ({
	api: createApiClient({ baseUrl: 'http://api.test', fetch: (...a) => fetchMock(...a) })
}));

const { billingConfig, createCheckout } = await import('./billing.ts');

const json = (status: number, body: unknown) =>
	new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

describe('billing api', () => {
	it('reads the public config without credentials', async () => {
		fetchMock.mockResolvedValueOnce(
			json(200, { enabled: false, mock: false, publishable_key: '', subscriptions: false })
		);
		expect((await billingConfig()).enabled).toBe(false);
		const [url, init] = fetchMock.mock.calls.at(-1)!;
		expect(url).toBe('http://api.test/api/v1/billing/config');
		expect(new Headers(init.headers).has('Authorization')).toBe(false);
	});

	it('posts the checkout mode and returns the redirect url', async () => {
		fetchMock.mockResolvedValueOnce(
			json(200, { session_id: 'cs_test_1', url: 'https://checkout.stripe.com/c/pay/cs_test_1' })
		);
		const session = await createCheckout('subscription');
		expect(session.url).toContain('checkout.stripe.com');
		const [url, init] = fetchMock.mock.calls.at(-1)!;
		expect(url).toBe('http://api.test/api/v1/billing/checkout');
		expect(init.method).toBe('POST');
		expect(JSON.parse(init.body)).toEqual({ mode: 'subscription' });
	});
});
