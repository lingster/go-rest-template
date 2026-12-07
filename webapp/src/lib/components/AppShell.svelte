<script lang="ts">
	import { onMount, type Snippet } from 'svelte';
	import { goto } from '$app/navigation';
	import { gotoPath } from '../navigation.ts';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { session } from '../stores/session.svelte.ts';
	import Button from './Button.svelte';
	import NavMenu from './NavMenu.svelte';

	interface Props {
		requireAdmin?: boolean;
		children: Snippet;
	}

	let { requireAdmin = false, children }: Props = $props();

	const links = $derived([
		{ href: resolve('/(app)/dashboard'), label: 'Dashboard' },
		{ href: resolve('/(app)/settings/profile'), label: 'Profile' },
		{ href: resolve('/(app)/settings/security'), label: 'Security' },
		...(session.isAdmin ? [{ href: resolve('/(admin)/admin'), label: 'Admin' }] : [])
	]);

	const allowed = $derived(session.isAuthenticated && (!requireAdmin || session.isAdmin));

	onMount(() => {
		void session.init();
	});

	$effect(() => {
		if (!session.ready) return;
		if (!session.isAuthenticated) {
			const back = encodeURIComponent(page.url.pathname + page.url.search);
			void gotoPath(`${resolve('/(auth)/login')}?redirect=${back}`, { replaceState: true });
		} else if (requireAdmin && !session.isAdmin) {
			void goto(resolve('/(app)/dashboard'), { replaceState: true });
		}
	});

	async function signOut() {
		await session.signOut();
		await goto(resolve('/(auth)/login'));
	}
</script>

{#if allowed}
	<NavMenu {links}>
		{#snippet brand()}
			<a
				href={resolve('/(app)/dashboard')}
				class="py-3 font-semibold text-text no-underline hover:underline">SaaS Starter</a
			>
		{/snippet}
		{#snippet actions()}
			<!-- The address only fits from lg; the sign-out button is always reachable. -->
			<span class="text-muted md:hidden lg:inline">{session.user?.email}</span>
			<Button variant="secondary" onclick={signOut}>Sign out</Button>
		{/snippet}
	</NavMenu>
	<main id="main" tabindex="-1" class="mx-auto max-w-5xl px-4 py-6 sm:py-8">
		{@render children()}
	</main>
{:else}
	<main id="main" tabindex="-1">
		<p class="p-8 text-center text-sm text-muted" role="status">Loading...</p>
	</main>
{/if}
