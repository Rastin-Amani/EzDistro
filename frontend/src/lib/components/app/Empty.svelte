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
		? "flex flex-col items-start rounded-xl border border-dashed border-border bg-muted/35 p-4"
		: "flex flex-col items-center justify-center rounded-2xl border border-dashed border-border bg-muted/25 px-6 py-10 text-center"}
>
	{#if icon && !compact}
		<span class="grid size-12 place-items-center rounded-2xl border border-border bg-card text-primary shadow-[var(--shadow-card)]" aria-hidden="true">
			<Inbox class="size-5" strokeWidth={1.7} />
		</span>
	{/if}
	<h3 class={`${icon && !compact ? "mt-4" : ""} text-[0.9375rem] font-semibold tracking-[-0.01em]`}>{title}</h3>
	{#if hint}
		<p class={`mt-1.5 max-w-md text-sm leading-relaxed text-muted-foreground ${compact ? "" : "text-center"}`}>{hint}</p>
	{/if}
	{#if children}<div class="mt-4">{@render children()}</div>{/if}
</div>
