<script lang="ts">
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { listOf, toInt, locDt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();
	let records = $derived(listOf<Record<string, any>>(ctx.records));
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">Publish</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Article publish history on WordPress.</p>
</div>

{#if records.length}
	<section class="overflow-hidden rounded-xl border border-border bg-card">
		<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">Publish history</h3>
			<span class="text-xs tabular-nums text-muted-foreground">{records.length}</span>
		</div>
		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead>
					<tr class="border-b border-border text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
						<th class="px-4 py-2.5 text-start font-normal">Article</th>
						<th class="px-3 py-2.5 text-start font-normal">Attempt</th>
						<th class="px-3 py-2.5 text-start font-normal">Mode</th>
						<th class="px-3 py-2.5 text-start font-normal">Status</th>
						<th class="px-3 py-2.5 text-start font-normal">Post ID</th>
						<th class="px-3 py-2.5 text-start font-normal">URL</th>
						<th class="px-4 py-2.5 text-start font-normal">Time</th>
					</tr>
				</thead>
				<tbody class="divide-y divide-border">
					{#each records as r (r.id)}
						<tr class="transition-colors hover:bg-muted/35">
							<td class="max-w-56 px-4 py-3">
								{#if r.article}<a class="block truncate text-xs font-medium hover:text-primary" href={`/projects/${projectId}/articles/${r.article}`}>{r.article}</a>{:else}—{/if}
							</td>
							<td class="px-3 py-3 text-xs">{toInt(r.attempt) || 1}</td>
							<td class="px-3 py-3"><StatusBadge status={r.mode} label={String(r.mode ?? "—")} /></td>
							<td class="px-3 py-3"><StatusBadge status={r.status} /></td>
							<td class="px-3 py-3 text-xs">{r.wordpressPostId || "—"}</td>
							<td class="max-w-44 px-3 py-3 text-xs">
								{#if r.wordpressUrl}
									<a href={r.wordpressUrl} target="_blank" rel="noopener" dir="ltr" class="block truncate text-primary hover:underline">{r.wordpressUrl}</a>
								{:else}—{/if}
							</td>
							<td class="whitespace-nowrap px-4 py-3 text-xs text-muted-foreground">{locDt(r.created)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</section>
{:else}
	<Empty title="No publishes recorded yet" hint="Publish an article from its workspace and it will show up here." compact />
{/if}
