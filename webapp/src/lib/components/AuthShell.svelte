<script lang="ts">
	import type { Snippet } from 'svelte';
	import { resolve } from '$app/paths';

	interface Props {
		title: string;
		subtitle?: string;
		children: Snippet;
		footer?: Snippet;
	}

	let { title, subtitle, children, footer }: Props = $props();
</script>

<main id="main" tabindex="-1" class="flex min-h-dvh flex-col justify-center px-4 py-10">
	<div class="mx-auto w-full max-w-md">
		<a
			href={resolve('/')}
			class="block text-center text-lg font-semibold text-text no-underline hover:underline"
			>SaaS Starter</a
		>
		<h1 class="mt-6 text-center text-2xl font-bold tracking-tight">{title}</h1>
		{#if subtitle}
			<p class="mt-2 text-center text-sm text-muted">{subtitle}</p>
		{/if}
		<div class="surface mt-6 space-y-4 p-6">
			{@render children()}
		</div>
		{#if footer}
			<div class="mt-4 text-center text-sm text-muted">
				{@render footer()}
			</div>
		{/if}
	</div>
</main>
