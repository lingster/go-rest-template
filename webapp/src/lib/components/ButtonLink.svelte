<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLAnchorAttributes } from 'svelte/elements';
	import { buttonClasses, type ButtonVariant } from './button-styles.ts';

	interface Props extends HTMLAnchorAttributes {
		href: string;
		variant?: ButtonVariant;
		fullWidth?: boolean;
		children: Snippet;
	}

	let {
		href,
		variant = 'primary',
		fullWidth = false,
		class: extra = '',
		children,
		...rest
	}: Props = $props();
</script>

<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- callers pass resolve()d paths -->
<a {href} class="{buttonClasses(variant, fullWidth)} {extra}" {...rest}>
	{@render children()}
</a>
