<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		title?: string;
		description?: string;
		children: Snippet;
		actions?: Snippet;
	}

	let { title, description, children, actions }: Props = $props();
</script>

<section class="surface p-5 sm:p-6">
	{#if title || actions}
		<header class="mb-4 flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0">
				{#if title}<h2 class="text-base font-semibold">{title}</h2>{/if}
				{#if description}
					<p class="mt-1 text-sm text-muted">{description}</p>
				{/if}
			</div>
			{#if actions}<div class="flex flex-wrap gap-2">{@render actions()}</div>{/if}
		</header>
	{/if}
	{@render children()}
</section>
