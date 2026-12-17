<script lang="ts">
	import { FileText, ChevronRight } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { listOf, toInt, locDt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();
	let articles = $derived(listOf<Record<string, any>>(ctx.articles));
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">Articles</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Articles generated for this project.</p>
</div>

{#if articles.length}
	<div class="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
		{#each articles as a (a.id)}
			<a href={`/projects/${projectId}/articles/${a.id}/workspace`} class="group min-w-0 rounded-xl border border-border bg-card transition-colors hover:border-primary/40">
				<div class="flex h-full flex-col gap-2 p-5">
					<div class="flex items-start justify-between gap-2">
						<h3 class="line-clamp-2 min-w-0 text-sm font-semibold leading-snug">{a.title}</h3>
						<span class="flex-none"><StatusBadge status={a.status} /></span>
					</div>
					<div class="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 pt-2 text-xs text-muted-foreground">
						<span class="tabular-nums">{toInt(a.wordCount)} words</span>
						<span class="tabular-nums">{locDt(a.updated)}</span>
						{#if a.wordpressUrl}
							<span class="flex items-center gap-1 text-success"><span class="size-1.5 rounded-full bg-success" aria-hidden="true"></span>Published</span>
						{/if}
						<ChevronRight class="ms-auto size-3.5 transition-transform group-hover:translate-x-0.5 group-hover:text-primary" />
					</div>
				</div>
			</a>
		{/each}
	</div>
{:else}
	<Empty title="No articles yet" hint="Pick an idea from the content plan and write your first article.">
		<Button size="sm" href={`/projects/${projectId}?tab=topics`}>Open content plan</Button>
	</Empty>
{/if}
