import { api } from './http.ts';

/** Public billing configuration (GET /billing/config). `enabled` is false until Stripe is configured. */
export interface BillingConfig {
	enabled: boolean;
	/** true while checkout is simulated by the API: no payment is taken */
	mock: boolean;
	publishable_key: string;
	/** true when the API has a Stripe price id, so `subscription` checkouts work */
	subscriptions: boolean;
}

export type CheckoutMode = 'payment' | 'subscription';

export interface CheckoutSession {
	session_id: string;
	/** Hosted Stripe Checkout page (or, in mock mode, the success page) to send the browser to. */
	url: string;
}

export const billingConfig = () =>
	api.request<BillingConfig>('/billing/config', { method: 'GET', auth: false });

/** The amount/price is fixed by the API's configuration; the client only picks the mode. */
export const createCheckout = (mode: CheckoutMode = 'payment') =>
	api.request<CheckoutSession>('/billing/checkout', { method: 'POST', body: { mode } });
