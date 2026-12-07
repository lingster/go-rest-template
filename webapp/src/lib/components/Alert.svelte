<script lang="ts">
	import type { Snippet } from 'svelte';

	type Variant = 'error' | 'success' | 'info' | 'warning';

	interface Props {
		variant?: Variant;
		children: Snippet;
	}

	let { variant = 'info', children }: Props = $props();

	const styles: Record<Variant, string> = {
		error: 'bg-danger-surface text-danger-text ring-danger-border',
		success: 'bg-success-surface text-success-text ring-success-border',
		info: 'bg-info-surface text-info-text ring-info-border',
		warning: 'bg-warning-surface text-warning-text ring-warning-border'
	};
</script>

<div
	role={variant === 'error' ? 'alert' : 'status'}
	class="rounded-md p-3 text-sm ring-1 {styles[variant]}"
>
	{@render children()}
</div>
