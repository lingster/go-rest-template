<script lang="ts">
	import { resolve } from '$app/paths';
	import ButtonLink from '#lib/components/ButtonLink.svelte';
	import NavMenu from '#lib/components/NavMenu.svelte';
	import Seo from '#lib/components/Seo.svelte';
	import { MAIN_SITE_URL, SITE_NAME, TAGLINE } from '#lib/seo.ts';

	const features = [
		{
			title: 'Secure authentication',
			body: 'Email and password, email verification and password reset.'
		},
		{ title: 'Two-factor and passkeys', body: 'TOTP with recovery codes, plus WebAuthn passkeys.' },
		{ title: 'Admin console', body: 'Manage users, roles, sessions and review the audit log.' }
	];
</script>

<Seo
	title="{SITE_NAME} – {TAGLINE}"
	description="Sign in to {SITE_NAME} to manage your account and security settings, including two-factor authentication and passkeys."
	canonical={MAIN_SITE_URL}
/>

<NavMenu links={[{ href: resolve('/(auth)/login'), label: 'Sign in' }]} label="Site">
	{#snippet brand()}
		<span class="py-3 text-lg font-semibold">{SITE_NAME}</span>
	{/snippet}
	{#snippet actions()}
		<ButtonLink href={resolve('/(auth)/register')}>Get started</ButtonLink>
	{/snippet}
</NavMenu>

<main id="main" tabindex="-1" class="mx-auto max-w-5xl px-4 py-12 sm:py-24">
	<div class="text-center">
		<h1 class="text-4xl font-bold tracking-tight sm:text-6xl">Ship your SaaS faster</h1>
		<p class="mx-auto mt-6 max-w-2xl text-lg text-muted">
			Authentication, security and administration are already done. Focus on what makes your product
			unique.
		</p>
		<div class="mt-8 flex flex-wrap justify-center gap-3">
			<ButtonLink href={resolve('/(auth)/register')}>Create an account</ButtonLink>
			<ButtonLink href={resolve('/(auth)/login')} variant="secondary">Sign in</ButtonLink>
		</div>
	</div>

	<ul class="mt-12 grid gap-6 sm:mt-16 sm:grid-cols-3">
		{#each features as f (f.title)}
			<li class="surface p-5">
				<h2 class="font-semibold">{f.title}</h2>
				<p class="mt-2 text-sm text-muted">{f.body}</p>
			</li>
		{/each}
	</ul>
</main>
