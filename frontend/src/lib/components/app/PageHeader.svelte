<script lang="ts">
	import type { Snippet } from "svelte";

	let {
		title,
		subtitle = "",
		eyebrow = "",
		children,
	}: { title: string; subtitle?: string; eyebrow?: string; children?: Snippet } = $props();
</script>

<header class="relative mb-8 border-b border-border pb-6 motion-safe:animate-rise sm:mb-9 sm:pb-7">
	<div class="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
		<div class="min-w-0 max-w-3xl">
			{#if eyebrow}
				<p class="flex items-center gap-2 mono-label text-muted-foreground">
					<span class="size-1.5 flex-none rounded-full bg-primary shadow-[0_0_0_4px_color-mix(in_oklab,var(--primary)_16%,transparent)]" aria-hidden="true"></span>
					{eyebrow}
				</p>
			{/if}
			<h1 class="mt-2.5 display-title text-foreground">{title}</h1>
			{#if subtitle}
				<p class="mt-3 max-w-2xl text-[0.9375rem] leading-relaxed text-muted-foreground">{subtitle}</p>
			{/if}
		</div>
		{#if children}
			<div class="flex flex-wrap items-center gap-2 pb-0.5">{@render children()}</div>
		{/if}
	</div>
</header>
