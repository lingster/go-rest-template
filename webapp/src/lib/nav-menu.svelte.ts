/** Logic behind `NavMenu`, kept out of the component so it is unit-testable. */

/** Viewport width at which the inline (non-burger) navigation takes over. */
export type NavBreakpoint = 'md' | 'lg';

export const BREAKPOINT_QUERY: Record<NavBreakpoint, string> = {
	md: '(min-width: 48rem)',
	lg: '(min-width: 64rem)'
};

export interface NavLink {
	href: string;
	label: string;
}

/** True when `pathname` is `href` or lives below it ("/admin" is active on "/admin/users"). */
export function isActiveLink(pathname: string, href: string): boolean {
	const path = trimTrailingSlash(pathname);
	const target = trimTrailingSlash(href);
	return target === '' ? path === '' : path === target || path.startsWith(`${target}/`);
}

function trimTrailingSlash(path: string): string {
	return path.endsWith('/') ? path.slice(0, -1) : path;
}

/** True when `target` is outside every given container (used for click/focus-outside dismissal). */
export function isOutside(
	target: EventTarget | null,
	...containers: (Pick<Node, 'contains'> | null | undefined)[]
): boolean {
	return !containers.some((c) => c?.contains(target as Node | null));
}

/** Open/closed state of a disclosure menu. */
export class MenuState {
	open = $state(false);

	toggle = () => {
		this.open = !this.open;
	};

	close = () => {
		this.open = false;
	};

	/** Close on Escape. Returns true when it closed, so the caller can restore focus. */
	handleKey(event: Pick<KeyboardEvent, 'key'>): boolean {
		if (!this.open || event.key !== 'Escape') return false;
		this.open = false;
		return true;
	}

	/** Close when the pointer/focus lands outside the menu and its trigger. */
	handleOutside(target: EventTarget | null, ...containers: Parameters<typeof isOutside>[1][]) {
		if (this.open && isOutside(target, ...containers)) this.open = false;
	}
}
