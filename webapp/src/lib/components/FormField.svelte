<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLInputAttributes } from 'svelte/elements';

	interface Props extends Omit<HTMLInputAttributes, 'value'> {
		label: string;
		id: string;
		value?: string;
		error?: string;
		hint?: string;
		trailing?: Snippet;
	}

	let {
		label,
		id,
		value = $bindable(''),
		error,
		hint,
		type = 'text',
		trailing,
		...rest
	}: Props = $props();
</script>

<div>
	<label for={id} class="block text-sm font-medium text-text">{label}</label>
	<div class="relative mt-1">
		<input
			{id}
			{type}
			bind:value
			aria-invalid={error ? 'true' : undefined}
			aria-describedby={error ? `${id}-error` : hint ? `${id}-hint` : undefined}
			class="field-control {trailing ? 'pr-16' : ''}"
			{...rest}
		/>
		{#if trailing}
			<div class="absolute inset-y-0 right-0 flex items-center pr-2">{@render trailing()}</div>
		{/if}
	</div>
	{#if error}
		<p id="{id}-error" class="mt-1 text-sm text-danger-text">{error}</p>
	{:else if hint}
		<p id="{id}-hint" class="mt-1 text-xs text-muted">{hint}</p>
	{/if}
</div>
