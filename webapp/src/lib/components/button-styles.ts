export type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost';

const base =
	'inline-flex min-h-11 items-center justify-center gap-2 rounded-md px-4 py-2 text-center text-sm font-semibold no-underline shadow-xs disabled:cursor-not-allowed disabled:opacity-60 sm:min-h-10';

const variants: Record<ButtonVariant, string> = {
	primary: 'bg-primary text-primary-contrast hover:bg-primary-hover',
	secondary: 'bg-surface text-text ring-1 ring-field hover:bg-surface-2',
	danger: 'bg-danger text-danger-contrast hover:bg-danger-hover',
	ghost: 'text-text shadow-none hover:bg-surface-2'
};

/** Shared look for `<Button>` and `<ButtonLink>` so both stay in sync. */
export function buttonClasses(variant: ButtonVariant = 'primary', fullWidth = false): string {
	return `${base} ${variants[variant]}${fullWidth ? ' w-full' : ''}`;
}
