<script lang="ts">
	import { Play, Search } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Switch } from "$lib/components/ui/switch";
	import { Badge } from "$lib/components/ui/badge";
	import { runAction } from "$lib/api";
	import { listOf, toInt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();
	let settings = $derived<Record<string, any>>(ctx.settings ?? {});

	let query = $state("");
	let candidateCount = $state("20");
	let threshold = $state("0.35");
	let rerank = $state(false);
	let rerankTopN = $state("8");
	let busy = $state(false);
	let result = $state<Record<string, any> | null>(null);

	$effect(() => {
		const s = settings;
		candidateCount = String(s.retrievalTopK ?? 20);
		threshold = String(s.similarityThreshold ?? 0.35);
		rerank = !!s.rerankingEnabled;
		rerankTopN = String(s.rerankerTopN ?? 8);
	});

	async function diagnose(e: SubmitEvent) {
		e.preventDefault();
		if (!query.trim()) return;
		busy = true;
		const env = await runAction(`/projects/${projectId}/retrieval/diagnose`, {
			query,
			candidate_count: candidateCount,
			similarity_threshold: threshold,
			rerank_enabled: rerank,
			rerank_top_n: rerankTopN,
		});
		busy = false;
		if (env.kind === "template") result = env.context ?? {};
	}

	let results = $derived(listOf<Record<string, any>>(result?.results));
	let context = $derived<Record<string, any>>((result?.context ?? {}) as Record<string, any>);
	function num(v: unknown): string {
		const n = Number(v);
		return Number.isFinite(n) ? n.toFixed(3) : "—";
	}
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">Retrieval</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Diagnose and test the semantic retrieval pipeline.</p>
</div>

<section class="overflow-hidden rounded-xl border border-border bg-card">
	<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">Retrieval diagnostics</h3>
	</div>
	<form onsubmit={diagnose} class="flex flex-col gap-4 p-5">
		<p class="text-xs leading-relaxed text-muted-foreground">Enter a query to run real retrieval and inspect the result (embedding → Qdrant search → optional rerank). Defaults come from project settings.</p>
		<div class="relative">
			<Search class="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
			<Input bind:value={query} placeholder="e.g. Best SEO practices" class="ps-9" required aria-label="Search query" />
		</div>
		<div class="grid grid-cols-2 gap-4 sm:grid-cols-4">
			<label class="flex flex-col gap-1.5">
				<span class="text-[0.8125rem] font-medium text-foreground/85">Candidate count</span>
				<Input type="number" bind:value={candidateCount} />
				<span class="text-xs text-muted-foreground">Chunks before reranking.</span>
			</label>
			<label class="flex flex-col gap-1.5">
				<span class="text-[0.8125rem] font-medium text-foreground/85">Similarity threshold</span>
				<Input type="number" step="0.05" bind:value={threshold} />
				<span class="text-xs text-muted-foreground">Minimum score to qualify.</span>
			</label>
			<div class="flex flex-col gap-1.5">
				<span class="text-[0.8125rem] font-medium text-foreground/85">Rerank</span>
				<label class="flex h-10 items-center gap-2 rounded-[10px] border border-input bg-card px-3">
					<Switch bind:checked={rerank} />
					<span class="text-sm text-muted-foreground">{rerank ? "Active" : "Inactive"}</span>
				</label>
			</div>
			<label class="flex flex-col gap-1.5">
				<span class="text-[0.8125rem] font-medium text-foreground/85">Final results (Top N)</span>
				<Input type="number" bind:value={rerankTopN} />
				<span class="text-xs text-muted-foreground">Chunks after reranking.</span>
			</label>
		</div>
		<div>
			<Button type="submit" size="sm" disabled={busy}><Play class="size-4" /> {busy ? "Running…" : "Run retrieval"}</Button>
		</div>
	</form>
</section>

{#if result}
	<div class="mt-4 flex flex-col gap-4 motion-safe:animate-fade">
		<section class="overflow-hidden rounded-xl border border-border bg-card">
			<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h3 class="text-sm font-semibold">Results for: “{result.query}”</h3>
			</div>
			<div class="flex flex-col gap-2 p-5">
				<p class="text-xs text-muted-foreground">
					{results.length} results — candidates: {result.options?.candidate_count}
					{#if result.options?.similarity_threshold} — Threshold: {result.options.similarity_threshold}{/if}
					{#if result.options?.rerank} — Rerank: {result.options.rerank_top_n} final results{/if}
				</p>
				{#if results.length}
					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead>
								<tr class="border-b border-border text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
									<th class="px-2 py-2 text-start font-normal">#</th>
									<th class="px-2 py-2 text-start font-normal">Title</th>
									<th class="px-2 py-2 text-start font-normal">URL</th>
									<th class="px-2 py-2 text-start font-normal">Vector</th>
									<th class="px-2 py-2 text-start font-normal">Rerank</th>
									<th class="px-2 py-2 text-start font-normal">Final</th>
									<th class="px-2 py-2 text-start font-normal">Snippet</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each results as r, i (i)}
									<tr>
										<td class="px-2 py-2 text-xs text-muted-foreground">{i + 1}</td>
										<td class="max-w-40 px-2 py-2 text-xs"><p class="truncate">{r.title}</p></td>
										<td class="max-w-40 px-2 py-2 text-xs">
											{#if r.source_url}<a href={r.source_url} target="_blank" rel="noopener" dir="ltr" class="block truncate text-primary hover:underline">{r.source_url}</a>{:else}—{/if}
										</td>
										<td class="px-2 py-2 font-mono text-xs">{num(r.vector_score)}</td>
										<td class="px-2 py-2 font-mono text-xs">{r.rerank_score != null ? num(r.rerank_score) : "—"}</td>
										<td class="px-2 py-2 font-mono text-xs font-bold text-primary">{num(r.final_score)}</td>
										<td class="max-w-60 px-2 py-2 text-xs"><p class="truncate">{r.snippet}</p></td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{:else}
					<p class="py-4 text-center text-sm text-muted-foreground">No results found (check the similarity threshold or whether the index is empty).</p>
				{/if}
			</div>
		</section>

		{#if listOf(context.links).length}
			<section class="overflow-hidden rounded-xl border border-border bg-card">
				<div class="border-b border-border px-5 py-3.5">
					<h3 class="mono-label text-muted-foreground">Internal link candidates ({listOf(context.links).length})</h3>
				</div>
				<div class="p-5">
					<ul class="flex flex-col gap-1.5">
						{#each listOf<Record<string, any>>(context.links) as link (link.url)}
							<li class="flex items-center justify-between gap-2 rounded-[10px] border border-border px-3 py-2 text-sm">
								<span class="truncate font-medium">{link.title}</span>
								<span class="truncate text-xs text-muted-foreground" dir="ltr">{link.url}</span>
								<Badge variant="secondary" class="rounded-lg bg-primary/10 text-primary">{Number(link.relevance_score).toFixed(2)}</Badge>
							</li>
						{/each}
					</ul>
				</div>
			</section>
		{/if}

		{#if listOf(context.passages).length}
			<section class="overflow-hidden rounded-xl border border-border bg-card">
				<div class="border-b border-border px-5 py-3.5">
					<h3 class="mono-label text-muted-foreground">Prompt context ({listOf(context.passages).length} chunks — {toInt(context.used_chars)} characters)</h3>
				</div>
				<div class="p-5">
					<pre class="max-h-72 overflow-auto whitespace-pre-wrap rounded-[10px] bg-muted/60 p-3 text-xs">{context.format_for_prompt}</pre>
				</div>
			</section>
		{/if}
	</div>
{/if}
