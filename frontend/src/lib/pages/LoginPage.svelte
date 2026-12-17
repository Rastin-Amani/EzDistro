<script lang="ts">
	import { getPage } from "$lib/api";
	import { router } from "$lib/router.svelte";
	import { setShellContext } from "$lib/store.svelte";
	import Logo from "$lib/components/app/Logo.svelte";
	import ThemeSwitcher from "$lib/components/app/ThemeSwitcher.svelte";

	let ctx = $state<Record<string, any> | null>(null);
	let phase = $state<"loading" | "ready" | "error">("loading");
	let reloadKey = $state(0);

	let boot = (globalThis as any).__EZ_BOOT__ ?? {};
	let appName = $derived(String(ctx?.appName || boot.appName || "EzDistro"));
	let appVersion = $derived(String(ctx?.appVersion || boot.appVersion || ""));

	$effect(() => {
		reloadKey;
		void router.url;
		let cancelled = false;
		(async () => {
			phase = "loading";
			const env = await getPage("/login" + router.search);
			if (cancelled) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext({ user: null });
				phase = "ready";
			} else if (env.kind === "redirect") {
				// handled by envelope
			} else {
				phase = "error";
			}
		})();
		return () => {
			cancelled = true;
		};
	});

	const features = [
		{
			label: "Topics",
			hint: "Find what your audience searches for",
			path: "M10.5 4.25a6.25 6.25 0 1 0 0 12.5 6.25 6.25 0 0 0 0-12.5Zm4.5 10.75 5 5",
		},
		{
			label: "Article",
			hint: "Draft, review and refine with AI",
			path: "M7.5 3.75h6l4.75 4.75v11.75h-11V3.75Zm6 0V9h4.75M10 13h5m-5 3h5",
		},
		{
			label: "Publish",
			hint: "Send it live to WordPress",
			path: "M12 15.75V3.75m0 0-4.5 4.5m4.5-4.5 4.5 4.5M5.25 14.25v5.25h13.5v-5.25",
		},
	];
</script>

<main class="min-h-dvh bg-background text-foreground">
	<div class="mx-auto grid min-h-dvh w-full max-w-7xl lg:grid-cols-[minmax(0,1fr)_minmax(26rem,34rem)]">
		<aside class="hidden flex-col justify-between border-e border-border bg-muted/50 px-8 py-10 lg:flex xl:px-14" aria-label="SEO automation and content generation platform">
			<div class="flex items-center gap-3">
				<Logo class="size-10" />
				<span class="text-lg font-extrabold tracking-tight">{appName}</span>
			</div>

			<div class="mx-auto w-full max-w-lg py-12">
				<p class="flex items-center gap-2 mono-label text-muted-foreground">
					<span class="h-px w-4 bg-primary" aria-hidden="true"></span>SEO automation and content generation platform
				</p>
				<h2 class="mt-4 text-[clamp(2rem,2.4vw+1rem,3.25rem)] font-extrabold leading-[1.02] tracking-[-0.04em]">
					From search opportunity to published article.
				</h2>
				<p class="mt-4 max-w-md text-[0.9375rem] leading-relaxed text-muted-foreground">
					Find the right topics, build articles, and publish them to WordPress.
				</p>

				<ol class="mt-10 flex flex-col gap-0.5 border-t border-border">
					{#each features as feature, index (feature.label)}
						<li class="flex items-center gap-3 border-b border-border py-3.5">
							<span class="grid size-9 flex-none place-items-center rounded-[10px] border border-border bg-card text-primary" aria-hidden="true">
								<svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke-width="1.6" stroke="currentColor" class="size-4">
									<path stroke-linecap="round" stroke-linejoin="round" d={feature.path} />
								</svg>
							</span>
							<span class="min-w-0">
								<span class="block text-sm font-semibold">{feature.label}</span>
								<span class="mt-0.5 block text-xs leading-relaxed text-muted-foreground">{feature.hint}</span>
							</span>
							<span class="ms-auto font-mono text-[0.7rem] tabular-nums text-muted-foreground">0{index + 1}</span>
						</li>
					{/each}
				</ol>
			</div>

			{#if appVersion}
				<p class="text-xs text-muted-foreground">Version {appVersion}</p>
			{/if}
		</aside>

		<section aria-labelledby="auth-title" class="relative flex min-h-dvh flex-col justify-center px-4 pb-12 pt-24 sm:px-8 lg:px-12 xl:px-16">
			<div class="absolute end-4 top-4 flex items-center gap-1" aria-label="Display settings">
				<ThemeSwitcher />
			</div>

			<div class="mx-auto w-full max-w-sm">
				<div class="mb-10 flex items-center gap-2.5 lg:hidden">
					<Logo class="size-10" />
					<span class="text-lg font-extrabold tracking-tight">{appName}</span>
				</div>

				{#if phase === "loading"}
					<div class="space-y-3" aria-busy="true">
						<div class="h-7 w-3/4 animate-pulse-soft rounded-lg bg-muted"></div>
						<div class="h-4 w-full animate-pulse-soft rounded bg-muted"></div>
						<div class="mt-8 h-12 w-full animate-pulse-soft rounded-[10px] bg-muted"></div>
						<div class="h-12 w-full animate-pulse-soft rounded-[10px] bg-muted"></div>
					</div>
				{:else if phase === "error"}
					<div class="rounded-xl border border-warning/30 bg-warning/5 px-4 py-3" role="alert">
						<p class="text-sm font-medium">Could not load the sign-in page.</p>
						<button type="button" class="mt-2 text-sm font-semibold text-primary hover:underline" onclick={() => (reloadKey += 1)}>Try again</button>
					</div>
				{:else}
					<header class="mb-7">
						<h1 id="auth-title" class="text-[1.75rem] font-extrabold leading-tight tracking-[-0.03em]">
							Sign in or create an account
						</h1>
						<p class="mt-2 text-sm leading-relaxed text-muted-foreground">
							Continue with {ctx?.provider_text || "Google or GitHub"}. We'll sign you in, or create your account if you're new.
						</p>
					</header>

					{#if ctx?.error}
						<div class={`mb-6 border-s-2 px-4 py-3 ${ctx?.toast_type === "warning" ? "border-warning bg-warning/5" : "border-destructive bg-destructive/5"}`} role={ctx?.toast_type === "warning" ? "status" : "alert"}>
							<p class="text-sm font-medium">{ctx.error}</p>
						</div>
					{/if}

					{#if ctx?.problem === "unavailable"}
						<div class="mb-6 border-s-2 border-warning bg-warning/5 px-4 py-3" role="status">
							<p class="text-sm font-medium">Sign-in is temporarily unavailable.</p>
							<p class="mt-1 text-xs leading-relaxed text-muted-foreground">The authentication service could not be reached. Try again in a moment.</p>
						</div>
					{:else if ctx?.problem === "not_configured"}
						<div class="mb-6 border-s-2 border-warning bg-warning/5 px-4 py-3" role="status">
							<p class="text-sm font-medium">Sign-in is not configured yet.</p>
							<p class="mt-1 text-xs leading-relaxed text-muted-foreground">An administrator needs to enable Google or GitHub sign-in.</p>
						</div>
					{/if}

					{#if ctx?.providers?.length}
						<div class="flex flex-col gap-3">
							{#each ctx.providers as provider (provider.name)}
								<a
									href={provider.href}
									rel="nofollow"
									class="inline-flex h-12 min-h-12 w-full items-center justify-center gap-3 rounded-[10px] border border-border bg-card px-4 text-[0.9375rem] font-semibold text-foreground transition-colors hover:border-foreground/25 hover:bg-muted/60"
								>
									{#if provider.name === "google"}
										<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 18 18" class="size-[1.125rem] flex-none" aria-hidden="true" focusable="false">
											<path fill="#4285F4" d="M17.64 9.2c0-.64-.06-1.25-.16-1.84H9v3.48h4.84a4.14 4.14 0 0 1-1.8 2.72v2.26h2.91c1.7-1.57 2.69-3.88 2.69-6.62Z" />
											<path fill="#34A853" d="M9 18c2.43 0 4.47-.8 5.96-2.18l-2.91-2.26c-.81.54-1.84.86-3.05.86-2.34 0-4.32-1.58-5.03-3.71H.96v2.33A9 9 0 0 0 9 18Z" />
											<path fill="#FBBC05" d="M3.97 10.71a5.4 5.4 0 0 1 0-3.42V4.96H.96a9 9 0 0 0 0 8.08l3.01-2.33Z" />
											<path fill="#EA4335" d="M9 3.58c1.32 0 2.5.45 3.44 1.35l2.58-2.59A9 9 0 0 0 .96 4.96l3.01 2.33C4.68 5.16 6.66 3.58 9 3.58Z" />
										</svg>
									{:else if provider.name === "github"}
										<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" class="size-[1.125rem] flex-none fill-current" aria-hidden="true" focusable="false">
											<path d="M12 .5C5.73.5.5 5.73.5 12c0 5.08 3.29 9.39 7.86 10.91.58.11.79-.25.79-.56v-2.17c-3.2.7-3.87-1.36-3.87-1.36-.53-1.34-1.29-1.7-1.29-1.7-1.05-.72.08-.71.08-.71 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.56-.29-5.25-1.28-5.25-5.69 0-1.26.45-2.29 1.19-3.1-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11 11 0 0 1 5.79 0c2.21-1.49 3.18-1.18 3.18-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.84 1.19 3.1 0 4.42-2.7 5.39-5.27 5.68.41.36.78 1.06.78 2.14v3.17c0 .31.21.68.8.56A11.51 11.51 0 0 0 23.5 12C23.5 5.73 18.27.5 12 .5Z" />
										</svg>
									{/if}
									<span>Continue with {provider.label}</span>
								</a>
							{/each}
						</div>
					{:else if ctx?.problem === "unavailable"}
						<button
							type="button"
							onclick={() => (reloadKey += 1)}
							class="inline-flex h-12 w-full items-center justify-center rounded-[10px] border border-border bg-card text-[0.9375rem] font-semibold transition-colors hover:bg-muted"
						>Try again</button>
					{/if}

					<p class="mt-8 text-center text-xs leading-relaxed text-muted-foreground">
						We only receive your name, email address and profile picture from your provider.
					</p>

					{#if appVersion}
						<p class="mt-10 text-center text-xs text-muted-foreground">Version {appVersion}</p>
					{/if}
				{/if}
			</div>
		</section>
	</div>
</main>
