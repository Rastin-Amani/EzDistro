<script lang="ts">
	import type { Snippet } from "svelte";

	let {
		title,
		hint = "",
		children,
	}: { title: string; hint?: string; children?: Snippet } = $props();
</script>

<div class="mb-3 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="text-lg font-semibold tracking-[-0.022em]">{title}</h2>
		{#if hint}
			<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">{hint}</p>
		{/if}
	</div>
	{#if children}
		<div class="flex flex-wrap items-center gap-2">{@render children()}</div>
	{/if}
</div>
