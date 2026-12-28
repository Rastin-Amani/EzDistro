<script lang="ts">
	import type { Snippet } from "svelte";
	import { Inbox } from "@lucide/svelte";

	let {
		title,
		hint = "",
		icon = true,
		compact = false,
		children,
	}: { title: string; hint?: string; icon?: boolean; compact?: boolean; children?: Snippet } = $props();
</script>

<div
	class={compact
		? "flex flex-col items-start rounded-lg border border-dashed border-border bg-muted/30 p-4"
		: "flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-muted/20 px-6 py-10 text-center"}
>
	{#if icon && !compact}
		<span class="grid size-10 place-items-center rounded-lg border border-border bg-card text-muted-foreground" aria-hidden="true">
			<Inbox class="size-5" strokeWidth={1.75} />
		</span>
	{/if}
	<h3 class={`${icon && !compact ? "mt-3" : ""} text-sm font-semibold tracking-[-0.01em]`}>{title}</h3>
	{#if hint}
		<p class={`mt-1 max-w-md text-sm leading-relaxed text-muted-foreground ${compact ? "" : "text-center"}`}>{hint}</p>
	{/if}
	{#if children}<div class="mt-4">{@render children()}</div>{/if}
</div>
