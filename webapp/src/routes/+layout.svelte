<script lang="ts">
	import './layout.css';
	import favicon from '#lib/assets/favicon.svg';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();
</script>

<svelte:head>
	<link rel="icon" href={favicon} />
</svelte:head>

<a
	href="#main"
	class="sr-only rounded-md bg-primary px-4 py-2 font-semibold text-primary-contrast no-underline focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60]"
>
	Skip to main content
</a>

{@render children()}
