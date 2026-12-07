import { describe, expect, it } from 'vitest';
import { isActiveLink, isOutside, MenuState } from './nav-menu.svelte.ts';

describe('isActiveLink', () => {
	it('matches the exact path and descendants, on segment boundaries', () => {
		expect(isActiveLink('/admin', '/admin')).toBe(true);
		expect(isActiveLink('/admin/users', '/admin')).toBe(true);
		expect(isActiveLink('/administrator', '/admin')).toBe(false);
		expect(isActiveLink('/dashboard', '/admin')).toBe(false);
	});

	it('ignores trailing slashes', () => {
		expect(isActiveLink('/admin/', '/admin')).toBe(true);
		expect(isActiveLink('/admin', '/admin/')).toBe(true);
	});

	it('only matches the root link on the root path', () => {
		expect(isActiveLink('/', '/')).toBe(true);
		expect(isActiveLink('/login', '/')).toBe(false);
	});
});

describe('isOutside', () => {
	const inside = { contains: (n: unknown) => n === 'in' };

	it('is false when any container holds the target', () => {
		expect(isOutside('in' as unknown as EventTarget, null, inside)).toBe(false);
	});

	it('is true when no container holds the target', () => {
		expect(isOutside('out' as unknown as EventTarget, inside, undefined)).toBe(true);
		expect(isOutside(null, inside)).toBe(true);
	});
});

describe('MenuState', () => {
	it('toggles and closes', () => {
		const m = new MenuState();
		expect(m.open).toBe(false);
		m.toggle();
		expect(m.open).toBe(true);
		m.toggle();
		expect(m.open).toBe(false);
		m.toggle();
		m.close();
		expect(m.open).toBe(false);
	});

	it('closes on Escape only while open and reports it', () => {
		const m = new MenuState();
		expect(m.handleKey({ key: 'Escape' })).toBe(false);
		m.toggle();
		expect(m.handleKey({ key: 'Enter' })).toBe(false);
		expect(m.open).toBe(true);
		expect(m.handleKey({ key: 'Escape' })).toBe(true);
		expect(m.open).toBe(false);
	});

	it('closes on an outside interaction but not an inside one', () => {
		const m = new MenuState();
		const inside = { contains: (n: unknown) => n === 'in' };
		m.toggle();
		m.handleOutside('in' as unknown as EventTarget, inside);
		expect(m.open).toBe(true);
		m.handleOutside('out' as unknown as EventTarget, inside);
		expect(m.open).toBe(false);
	});
});
