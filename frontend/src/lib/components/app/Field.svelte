<script lang="ts">
	import type { Snippet } from "svelte";

	let {
		label,
		hint = "",
		forId = undefined,
		class: className = "",
		children,
	}: {
		label: string;
		hint?: string;
		forId?: string;
		class?: string;
		children: Snippet;
	} = $props();
</script>

<div class={`flex min-w-0 flex-col gap-1.5 ${className}`}>
	<label for={forId} class="text-[0.8125rem] font-semibold leading-none tracking-[-0.005em] text-foreground">{label}</label>
	{@render children()}
	{#if hint}<p class="text-xs leading-relaxed text-muted-foreground">{hint}</p>{/if}
</div>
