import { describe, expect, it } from 'vitest';
import { buttonClasses } from './button-styles.ts';

describe('buttonClasses', () => {
	it('defaults to the primary variant using semantic tokens only', () => {
		const cls = buttonClasses();
		expect(cls).toContain('bg-primary');
		expect(cls).toContain('text-primary-contrast');
		expect(cls).not.toMatch(/\b(?:slate|indigo|red|white)\b|dark:/);
	});

	it('adds full width on request', () => {
		expect(buttonClasses('secondary', true)).toContain('w-full');
		expect(buttonClasses('secondary')).not.toContain('w-full');
	});

	it('gives every variant an explicit text colour', () => {
		for (const v of ['primary', 'secondary', 'danger', 'ghost'] as const) {
			expect(buttonClasses(v)).toMatch(/\btext-(?:primary-contrast|text|danger-contrast)\b/);
		}
	});
});
