<script lang="ts">
	import { page } from '$app/state';
	import { onMount } from 'svelte';
	import * as billingApi from '#lib/api/billing.ts';
	import Alert from '#lib/components/Alert.svelte';
	import Button from '#lib/components/Button.svelte';
	import Card from '#lib/components/Card.svelte';
	import { errorMessage } from '#lib/forms.ts';

	let config = $state<billingApi.BillingConfig | null>(null);
	let loading = $state(true);
	let buying = $state(false);
	let error = $state('');

	const result = $derived(page.url.searchParams.get('checkout'));

	onMount(async () => {
		try {
			config = await billingApi.billingConfig();
		} catch (err) {
			error = errorMessage(err);
		} finally {
			loading = false;
		}
	});

	/** Send the browser to Stripe's hosted Checkout (or, in mock mode, straight to the success page). */
	async function buy(mode: billingApi.CheckoutMode) {
		buying = true;
		error = '';
		try {
			window.location.assign((await billingApi.createCheckout(mode)).url);
		} catch (err) {
			error = errorMessage(err);
			buying = false;
		}
	}
</script>

<svelte:head><title>Billing</title></svelte:head>

<h1 class="text-2xl font-bold">Billing</h1>

<div class="mt-6 space-y-4">
	{#if result === 'success'}
		<Alert variant="success">Thank you, your payment was received.</Alert>
	{:else if result === 'cancelled'}
		<Alert variant="info">Checkout was cancelled. You have not been charged.</Alert>
	{/if}
	{#if error}<Alert variant="error">{error}</Alert>{/if}

	{#if loading}
		<p class="text-sm">Loading…</p>
	{:else if config?.enabled}
		<Card title="Buy" description="You will be redirected to Stripe's secure checkout page.">
			{#if config.mock}
				<Alert variant="warning">Mock mode: no real payment is taken.</Alert>
			{/if}
			<div class="mt-3 flex gap-2">
				<Button loading={buying} onclick={() => buy('payment')}>Buy</Button>
				{#if config.subscriptions}
					<Button variant="secondary" loading={buying} onclick={() => buy('subscription')}>
						Subscribe
					</Button>
				{/if}
			</div>
		</Card>
	{:else if !error}
		<p class="text-sm">Billing is not enabled.</p>
	{/if}
</div>
