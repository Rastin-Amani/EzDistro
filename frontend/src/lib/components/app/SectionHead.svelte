<script lang="ts">
	import type { Snippet } from "svelte";

	let {
		title,
		hint = "",
		children,
	}: { title: string; hint?: string; children?: Snippet } = $props();
</script>

<div class="mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="flex items-center gap-2.5 text-lg font-bold tracking-[-0.025em] sm:text-xl">
			<span class="h-4 w-1 flex-none rounded-full bg-primary" aria-hidden="true"></span>
			<span class="min-w-0">{title}</span>
		</h2>
		{#if hint}
			<p class="mt-1.5 max-w-2xl text-sm leading-relaxed text-muted-foreground">{hint}</p>
		{/if}
	</div>
	{#if children}
		<div class="flex flex-wrap items-center gap-2">{@render children()}</div>
	{/if}
</div>
