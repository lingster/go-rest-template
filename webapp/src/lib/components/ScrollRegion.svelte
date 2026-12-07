<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		/** Accessible name announced for the scrollable region (required by WCAG for focusable regions). */
		label: string;
		children: Snippet;
	}

	let { label, children }: Props = $props();
</script>

<!-- Focusable so keyboard users can scroll wide content (tables) sideways. -->
<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<div role="region" aria-label={label} tabindex="0" class="max-w-full overflow-x-auto rounded-md">
	{@render children()}
</div>
