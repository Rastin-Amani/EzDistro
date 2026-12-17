<script lang="ts">
	import { onDestroy } from "svelte";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { Badge } from "$lib/components/ui/badge";
	import { getPartial } from "$lib/api";
	import { listOf, locDt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();
	let events = $state<Record<string, any>[]>([]);

	$effect(() => {
		events = listOf<Record<string, any>>(ctx.events);
	});

	async function poll() {
		const env = await getPartial(`/projects/${projectId}/tabs/logs`, true);
		if (env.kind === "template" && Array.isArray(env.context?.events)) events = env.context.events;
	}

	const timer = setInterval(poll, 8000);
	onDestroy(() => clearInterval(timer));

	function dot(e: Record<string, any>) {
		const type = String(e.eventType || "");
		if (type.includes("error") || type === "error") return "bg-destructive";
		if (type.includes("retry") || type === "warning") return "bg-warning";
		if (type.includes("completed") || type === "info") return "bg-success";
		return "bg-primary";
	}
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">Events</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Project event history.</p>
</div>

{#if events.length}
	<section class="overflow-hidden rounded-xl border border-border bg-card">
		<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">Events</h3>
			<span class="text-xs tabular-nums text-muted-foreground">{events.length} events</span>
		</div>
		<ul class="divide-y divide-border" aria-live="polite">
			{#each events as e (e.id)}
				<li class="flex flex-wrap items-start gap-x-4 gap-y-2 px-5 py-3.5 transition-colors hover:bg-muted/25">
					<span class={`mt-1.5 size-1.5 flex-none rounded-full ${dot(e)}`} aria-hidden="true"></span>
					<div class="min-w-0 flex-1">
						<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
							<StatusBadge status={e.eventType} label={String(e.eventType ?? "event")} />
							<p class="min-w-0 break-words text-sm leading-relaxed text-foreground/85">{e.message || "—"}</p>
						</div>
					</div>
					<div class="flex flex-none items-center gap-2">
						{#if e.metadata && Object.keys(e.metadata).length}
							<details class="relative">
								<summary class="cursor-pointer list-none rounded-lg px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground">Data</summary>
								<pre class="absolute end-0 top-full z-30 mt-1 max-h-60 w-80 max-w-[calc(100vw-2rem)] overflow-auto rounded-xl border border-border bg-popover p-3 font-mono text-xs text-popover-foreground shadow-lg">{JSON.stringify(e.metadata, null, 2)}</pre>
							</details>
						{/if}
						<span class="whitespace-nowrap text-[0.7rem] tabular-nums text-muted-foreground">{locDt(e.created)}</span>
					</div>
				</li>
			{/each}
		</ul>
	</section>
{:else}
	<Empty title="No events recorded" hint="This website has no activity yet." compact />
{/if}
