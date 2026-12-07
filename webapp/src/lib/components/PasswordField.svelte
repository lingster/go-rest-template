<script lang="ts">
	import type { HTMLInputAttributes } from 'svelte/elements';
	import FormField from './FormField.svelte';

	interface Props extends Omit<HTMLInputAttributes, 'value' | 'type'> {
		label: string;
		id: string;
		value?: string;
		error?: string;
		hint?: string;
	}

	let { value = $bindable(''), ...rest }: Props = $props();
	let visible = $state(false);
</script>

<FormField {...rest} bind:value type={visible ? 'text' : 'password'}>
	{#snippet trailing()}
		<button
			type="button"
			class="inline-flex min-h-8 min-w-12 items-center justify-center rounded px-2 text-xs font-medium text-muted hover:text-text"
			aria-label={visible ? 'Hide password' : 'Show password'}
			onclick={() => (visible = !visible)}
		>
			{visible ? 'Hide' : 'Show'}
		</button>
	{/snippet}
</FormField>
