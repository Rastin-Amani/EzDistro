<script lang="ts">
	import type { Snippet } from "svelte";

	let {
		title,
		subtitle = "",
		children,
	}: { title: string; subtitle?: string; children?: Snippet } = $props();
</script>

<header class="mb-6 border-b border-border pb-5">
	<div class="flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
		<div class="min-w-0 max-w-3xl">
			<h1 class="display-title text-foreground">{title}</h1>
			{#if subtitle}
				<p class="mt-2 max-w-2xl text-sm leading-relaxed text-muted-foreground">{subtitle}</p>
			{/if}
		</div>
		{#if children}
			<div class="flex flex-wrap items-center gap-2 pb-0.5">{@render children()}</div>
		{/if}
	</div>
</header>
