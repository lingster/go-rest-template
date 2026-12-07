<script lang="ts">
	import type { Snippet } from 'svelte';
	import { afterNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import {
		BREAKPOINT_QUERY,
		isActiveLink,
		MenuState,
		type NavBreakpoint,
		type NavLink
	} from '../nav-menu.svelte.ts';

	interface Props {
		links: NavLink[];
		/** Logo / app name, always visible in the bar. */
		brand: Snippet;
		/** User actions (sign out, CTA), shown inside the panel on mobile and inline on desktop. */
		actions?: Snippet;
		/** Accessible name of the navigation landmark. */
		label?: string;
		/** Width from which the links are shown inline. Use `lg` when they do not fit at `md`. */
		breakpoint?: NavBreakpoint;
	}

	let { links, brand, actions, label = 'Main', breakpoint = 'md' }: Props = $props();

	// Tailwind needs complete class names, so the per-breakpoint variants are spelled out.
	const responsive = {
		md: {
			burger: 'md:hidden',
			scrim: 'md:hidden',
			closed: 'max-md:hidden',
			panel: 'md:contents',
			nav: 'md:flex-1',
			list: 'md:flex-row md:gap-1',
			link: 'md:min-h-10',
			actions: 'md:ml-auto md:flex md:flex-row md:items-center md:gap-3 md:border-0 md:pt-0 md:mt-0'
		},
		lg: {
			burger: 'lg:hidden',
			scrim: 'lg:hidden',
			closed: 'max-lg:hidden',
			panel: 'lg:contents',
			nav: 'lg:flex-1',
			list: 'lg:flex-row lg:gap-1',
			link: 'lg:min-h-10',
			actions: 'lg:ml-auto lg:flex lg:flex-row lg:items-center lg:gap-3 lg:border-0 lg:pt-0 lg:mt-0'
		}
	} as const;
	const cls = $derived(responsive[breakpoint]);

	const uid = $props.id();
	const panelId = `${uid}-menu`;
	const menu = new MenuState();

	let button = $state<HTMLButtonElement>();
	let panel = $state<HTMLDivElement>();

	// Navigating closes the menu (the bar persists across client-side route changes).
	afterNavigate(menu.close);

	// Crossing into the inline layout while open would leave the page scroll locked.
	$effect(() => {
		const query = matchMedia(BREAKPOINT_QUERY[breakpoint]);
		const onChange = () => query.matches && menu.close();
		query.addEventListener('change', onChange);
		return () => query.removeEventListener('change', onChange);
	});

	// The panel is an overlay, so the page behind it must not scroll.
	$effect(() => {
		const root = document.documentElement;
		root.classList.toggle('overflow-hidden', menu.open);
		return () => root.classList.remove('overflow-hidden');
	});

	function onKeydown(event: KeyboardEvent) {
		if (menu.handleKey(event)) button?.focus();
	}

	function onFocusOut(event: FocusEvent) {
		// relatedTarget is null when focus leaves the document; keep the menu open then.
		if (event.relatedTarget) menu.handleOutside(event.relatedTarget, panel, button);
	}
</script>

<svelte:window onkeydown={onKeydown} />
<svelte:document onpointerdown={(e) => menu.handleOutside(e.target, panel, button)} />

<header class="sticky top-0 z-50 border-b border-border bg-surface" onfocusout={onFocusOut}>
	{#if menu.open}
		<div class="fixed inset-x-0 top-14 bottom-0 bg-scrim {cls.scrim}" aria-hidden="true"></div>
	{/if}

	<div class="mx-auto flex min-h-14 max-w-5xl items-center gap-x-6 px-4">
		{@render brand()}
		<button
			bind:this={button}
			type="button"
			class="-mr-2 ml-auto inline-flex size-11 items-center justify-center rounded-md text-text hover:bg-surface-2 {cls.burger}"
			aria-label={menu.open ? 'Close menu' : 'Open menu'}
			aria-expanded={menu.open}
			aria-controls={panelId}
			onclick={menu.toggle}
		>
			<svg
				class="size-6"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				stroke-linecap="round"
				aria-hidden="true"
			>
				{#if menu.open}
					<path d="M6 6l12 12M18 6L6 18" />
				{:else}
					<path d="M4 7h16M4 12h16M4 17h16" />
				{/if}
			</svg>
		</button>

		<div
			bind:this={panel}
			id={panelId}
			class="absolute inset-x-0 top-full z-10 max-h-[calc(100dvh-3.5rem)] overflow-y-auto border-b border-border bg-surface px-4 pt-2 pb-4 shadow-lg {cls.panel} {menu.open
				? ''
				: cls.closed}"
		>
			<nav aria-label={label} class={cls.nav}>
				<ul class="flex flex-col {cls.list}">
					{#each links as link (link.href)}
						<li>
							<!-- eslint-disable svelte/no-navigation-without-resolve -- callers pass resolve()d paths -->
							<a
								href={link.href}
								aria-current={isActiveLink(page.url.pathname, link.href) ? 'page' : undefined}
								class="flex min-h-11 items-center rounded-md px-3 text-sm font-medium text-text no-underline hover:bg-surface-2 aria-[current=page]:bg-surface-2 aria-[current=page]:font-semibold aria-[current=page]:shadow-[inset_3px_0_0_var(--color-primary)] {cls.link}"
							>
								{link.label}
							</a>
							<!-- eslint-enable svelte/no-navigation-without-resolve -->
						</li>
					{/each}
				</ul>
			</nav>
			{#if actions}
				<div class="mt-2 flex flex-col gap-3 border-t border-border pt-3 text-sm {cls.actions}">
					{@render actions()}
				</div>
			{/if}
		</div>
	</div>
</header>
