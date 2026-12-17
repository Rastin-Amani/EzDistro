<script lang="ts">
	import { RefreshCw, LoaderCircle } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act } from "$lib/api";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, locDt, locInt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let metrics = $derived<Record<string, any> | null>(ctx.metrics ?? null);
	let runs = $derived(listOf<Record<string, any>>(ctx.runs));
	let documents = $derived(listOf<Record<string, any>>(ctx.documents));
	let indexedCount = $derived(Number(ctx.indexed_count ?? 0));
	let providerMetrics = $derived(listOf<Record<string, any>>(ctx.provider_metrics));

	let recentRuns = $derived(runs.slice(0, 7).reverse());
	let rmax = $derived(Math.max(0, ...recentRuns.map((r) => Number(r.indexedDocuments ?? 0))));

	let busy = $state("");
	async function run(kind: string, fn: () => Promise<any>) {
		if (busy) return;
		busy = kind;
		await fn();
		busy = "";
	}
	async function incremental() {
		await run("inc", () => act(`/projects/${projectId}/run-index`, {}));
	}
	async function fullReindex() {
		const ok = await confirmDialog({
			title: "Full reindex?",
			description: "Every document is re-embedded and old vectors are deleted. Continue?",
			confirmLabel: "Full reindex",
		});
		if (!ok) return;
		await run("full", () => act(`/projects/${projectId}/run-index`, { full: true }));
	}
	async function retryRun(r: Record<string, any>) {
		await run(`retry-${r.id}`, () => act(`/projects/${projectId}/index-runs/${r.id}/retry`, {}));
	}
	async function reindexDoc(d: Record<string, any>) {
		const ok = await confirmDialog({ title: "Reindex this document?", confirmLabel: "Reindex" });
		if (!ok) return;
		await run(`doc-${d.id}`, () => act(`/projects/${projectId}/documents/${d.id}/reindex`, { force: "1" }));
	}
</script>

<div class="mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="text-xl font-bold tracking-[-0.02em]">Indexing</h2>
		<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Indexing status, runs and documents.</p>
	</div>
	<div class="flex flex-wrap items-center gap-1.5">
		<Button size="sm" onclick={incremental} disabled={busy === "inc"} title="Indexes only changed documents — fast and cheap">
			{#if busy === "inc"}<LoaderCircle class="size-3.5 animate-spin" />{:else}<RefreshCw class="size-3.5" />{/if}
			Incremental indexing
		</Button>
		<Button variant="ghost" size="sm" class="text-warning hover:text-warning" onclick={fullReindex} disabled={busy === "full"} title="All documents are re-embedded — required after changing the embedding model/dimensions">
			Full reindex
		</Button>
	</div>
</div>

<div class="flex flex-col gap-4">
	{#if metrics}
		<div class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
			{@render stat("Indexed documents", metrics.indexed_documents, "text-success")}
			{@render stat("Stale documents", metrics.stale_documents, Number(metrics.stale_documents) ? "text-destructive" : "")}
			{@render stat("Generated articles", metrics.articles_generated, "")}
			{@render stat("Generated sections", metrics.sections_generated, "")}
			{@render stat("Published", metrics.articles_published, "text-success")}
			{@render stat("Failed jobs", metrics.failed_jobs, Number(metrics.failed_jobs) ? "text-destructive" : "")}
		</div>
	{/if}

	{#snippet stat(label: string, value: unknown, tone: string)}
		<div class="surface min-w-0 p-4">
			<p class="mono-label text-[0.65rem] text-muted-foreground">{label}</p>
			<p class={`mt-1 text-2xl font-extrabold tabular-nums ${tone}`}>{locInt(value ?? 0)}</p>
		</div>
	{/snippet}

	{#if providerMetrics.length}
		<section class="surface overflow-hidden">
			<details>
				<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3.5">
					<span class="mono-label text-muted-foreground">Provider metrics</span>
				</summary>
				<div class="overflow-x-auto border-t border-border p-5">
					<table class="w-full text-sm">
						<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
							<tr>
								<th class="px-3 py-2 font-medium">Provider</th>
								<th class="px-3 py-2 font-medium">Model</th>
								<th class="px-3 py-2 font-medium">Operation</th>
								<th class="px-3 py-2 font-medium">Count</th>
								<th class="px-3 py-2 font-medium">Success</th>
								<th class="px-3 py-2 font-medium">Average (ms)</th>
								<th class="px-3 py-2 font-medium">P95 (ms)</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-border">
							{#each providerMetrics as m, i (i)}
								<tr>
									<td class="px-3 py-2 text-xs" dir="ltr">{m.provider}</td>
									<td class="px-3 py-2 text-xs" dir="ltr">{m.model || "—"}</td>
									<td class="px-3 py-2 text-xs" dir="ltr">{m.operation}</td>
									<td class="px-3 py-2 text-xs tabular-nums">{m.requestCount}</td>
									<td class="px-3 py-2 text-xs tabular-nums">{(Number(m.successRate ?? 0) * 100).toFixed(1)}%</td>
									<td class="px-3 py-2 text-xs tabular-nums">{m.avgLatencyMs}</td>
									<td class="px-3 py-2 text-xs font-bold tabular-nums">{m.p95LatencyMs}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			</details>
		</section>
	{/if}

	{#if runs.length}
		<section class="surface overflow-hidden">
			<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h3 class="mono-label text-muted-foreground">Indexing runs</h3>
				<span class="text-xs text-muted-foreground">{runs.length} runs</span>
			</div>
			<div class="px-4 pt-3">
				<p class="mono-label mb-2 text-muted-foreground">Recent output</p>
				<div class="flex h-14 items-end gap-1 tabular-nums" role="img" aria-label="Indexed documents per recent run">
					{#each recentRuns as r (r.id)}
						{@const v = Number(r.indexedDocuments ?? 0)}
						{@const h = rmax ? Math.round((v / rmax) * 100) : 0}
						<span
							class={`block min-h-1 min-w-2 flex-1 rounded-xs ${r.status === "completed" ? "bg-primary/70" : r.status === "running" ? "bg-primary" : "bg-muted"}`}
							style={`height: ${h >= 8 ? h : v ? 8 : 3}%`}
							title={`${locDt(r.startedAt)}: ${v}`}
						></span>
					{/each}
				</div>
			</div>
			<div class="mt-3 overflow-x-auto">
				<table class="w-full text-sm">
					<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
						<tr>
							<th class="px-3 py-2 font-medium">Status</th>
							<th class="px-3 py-2 font-medium">Type</th>
							<th class="px-3 py-2 font-medium">Discovered</th>
							<th class="px-3 py-2 font-medium">Unchanged</th>
							<th class="px-3 py-2 font-medium">Changed</th>
							<th class="px-3 py-2 font-medium">Indexed</th>
							<th class="px-3 py-2 font-medium">Skipped</th>
							<th class="px-3 py-2 font-medium">Error</th>
							<th class="px-3 py-2 font-medium">Duration (s)</th>
							<th class="px-3 py-2 font-medium">Time</th>
							<th class="px-3 py-2"></th>
						</tr>
					</thead>
					<tbody class="divide-y divide-border">
						{#each runs as r (r.id)}
							<tr class="align-top transition-colors hover:bg-muted/30">
								<td class="px-3 py-2.5"><StatusBadge status={r.status} /></td>
								<td class="px-3 py-2.5"><StatusBadge status={r.trigger} /></td>
								<td class="px-3 py-2.5 text-xs tabular-nums">{Number(r.totalDocuments ?? 0)}</td>
								<td class="px-3 py-2.5 text-xs tabular-nums">{Number(r.unchangedDocuments ?? 0)}</td>
								<td class="px-3 py-2.5 text-xs tabular-nums">{Number(r.changedDocuments ?? 0)}</td>
								<td class="px-3 py-2.5 text-xs tabular-nums text-success">{Number(r.indexedDocuments ?? 0)}</td>
								<td class="px-3 py-2.5 text-xs tabular-nums">{Number(r.skippedDocuments ?? 0)}</td>
								<td class="max-w-40 px-3 py-2.5 text-xs">
									{#if r.error?.message}
										<p class="truncate text-destructive" title={String(r.error.message)}>{r.error.message}</p>
									{:else}—{/if}
								</td>
								<td class="px-3 py-2.5 text-xs tabular-nums">{Number(r.elapsedSeconds ?? 0)}</td>
								<td class="whitespace-nowrap px-3 py-2.5 text-xs text-muted-foreground">{locDt(r.startedAt)}</td>
								<td class="px-3 py-2.5 text-end">
									{#if r.status === "failed"}
										<Button variant="ghost" size="sm" class="h-7 px-2 text-xs text-primary" onclick={() => retryRun(r)} disabled={busy === `retry-${r.id}`}>
											Retry
										</Button>
									{/if}
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		</section>
	{/if}

	{#if documents.length}
		<section class="surface overflow-hidden">
			<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h3 class="mono-label text-muted-foreground">Recent documents</h3>
				<span class="text-xs text-muted-foreground">{indexedCount} indexed</span>
			</div>
			<div class="overflow-x-auto">
				<table class="w-full text-sm">
					<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
						<tr>
							<th class="px-3 py-2 font-medium">Title</th>
							<th class="px-3 py-2 font-medium">Source</th>
							<th class="px-3 py-2 font-medium">Embedding model</th>
							<th class="px-3 py-2 font-medium">Chunks</th>
							<th class="px-3 py-2 font-medium">Status</th>
							<th class="px-3 py-2 font-medium">Update</th>
							<th class="px-3 py-2"></th>
						</tr>
					</thead>
					<tbody class="divide-y divide-border">
						{#each documents as d (d.id)}
							<tr class="align-middle transition-colors hover:bg-muted/30">
								<td class="max-w-56 px-3 py-2.5 text-xs"><p class="truncate font-medium">{d.title}</p></td>
								<td class="px-3 py-2.5 text-xs text-muted-foreground" dir="ltr">{d.sourceType}:{d.sourceId}</td>
								<td class="px-3 py-2.5 text-xs text-muted-foreground" dir="ltr">{d.embeddingModel || "—"}</td>
								<td class="px-3 py-2.5 text-xs tabular-nums">{Number(d.chunkCount ?? 0)}</td>
								<td class="px-3 py-2.5"><StatusBadge status={d.indexStatus} /></td>
								<td class="whitespace-nowrap px-3 py-2.5 text-xs text-muted-foreground">{locDt(d.updated)}</td>
								<td class="px-3 py-2.5 text-end">
									<Button variant="ghost" size="sm" class="h-7 px-2 text-xs" onclick={() => reindexDoc(d)} disabled={busy === `doc-${d.id}`}>
										Reindex
									</Button>
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		</section>
	{:else if !runs.length}
		<Empty title="Nothing indexed yet." hint="Run incremental indexing to embed this site's content into the vector store." />
	{/if}
</div>
