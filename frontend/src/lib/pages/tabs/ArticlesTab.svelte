<script lang="ts">
	import { ChevronRight } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { listOf, toInt, locDt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();
	let articles = $derived(listOf<Record<string, any>>(ctx.articles));
</script>

<div class="mb-3 flex flex-wrap items-baseline justify-between gap-2">
	<div>
		<h2 class="text-lg font-semibold tracking-[-0.02em]">Articles</h2>
		<p class="mt-0.5 max-w-2xl text-sm leading-relaxed text-muted-foreground">Open an article to write, edit sections or review it.</p>
	</div>
	{#if articles.length}
		<span class="text-xs tabular-nums text-muted-foreground">{articles.length} {articles.length === 1 ? "article" : "articles"}</span>
	{/if}
</div>

{#if articles.length}
	<ul class="surface divide-y divide-border overflow-hidden">
		{#each articles as a (a.id)}
			<li class="group relative transition-colors hover:bg-muted/30">
				<div class="flex flex-col gap-2 px-4 py-3.5 sm:flex-row sm:items-center sm:gap-5 sm:px-5">
					<div class="min-w-0 flex-1">
						<h3 class="line-clamp-2 text-balance text-sm font-medium leading-snug tracking-[-0.005em]">
							<a href={`/projects/${projectId}/articles/${a.id}/workspace`} class="rounded-sm underline-offset-4 hover:underline">{a.title}</a>
						</h3>
						<div class="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
							<span class="tabular-nums">{toInt(a.wordCount)} words</span>
							<span class="tabular-nums">{locDt(a.updated)}</span>
							{#if a.wordpressUrl}
								<span class="inline-flex items-center gap-1.5">
									<span class="size-1.5 rounded-full bg-success" aria-hidden="true"></span>Live
								</span>
							{/if}
						</div>
					</div>
					<div class="flex flex-none items-center gap-3">
						<StatusBadge status={a.status} />
						<ChevronRight class="size-4 text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
					</div>
				</div>
			</li>
		{/each}
	</ul>
{:else}
	<Empty title="No articles yet" hint="Pick an idea from the content plan and write your first article.">
		<Button size="sm" href={`/projects/${projectId}?tab=topics`}>Open content plan</Button>
	</Empty>
{/if}
