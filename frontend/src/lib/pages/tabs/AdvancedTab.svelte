<script lang="ts">
	import { ChevronRight } from "@lucide/svelte";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	const groups = [
		{
			title: "Services & models",
			hint: "What the writer reads from and writes with",
			items: [
				{ tab: "integrations", label: "Connections", desc: "WordPress, AI providers, search and images" },
				{ tab: "ai_models", label: "AI models", desc: "Which model handles each step" },
				{ tab: "prompts", label: "Writing rules", desc: "Instructions and prompt versions" },
			],
		},
		{
			title: "Content pipeline",
			hint: "How your site is read, searched and illustrated",
			items: [
				{ tab: "images", label: "Article images", desc: "Generation and placement" },
				{ tab: "retrieval", label: "Search settings", desc: "Chunking, retrieval and reranking" },
				{ tab: "indexing", label: "Site health", desc: "Saved website content and indexing runs" },
			],
		},
		{
			title: "Diagnostics",
			hint: "When something needs a closer look",
			items: [
				{ tab: "jobs", label: "Technical task history", desc: "Every run for this website" },
				{ tab: "logs", label: "Diagnostic logs", desc: "Events and errors" },
			],
		},
	];
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">Advanced</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Connections and specialist tools. You do not need these for everyday content planning.</p>
</div>

<div class="grid gap-6 lg:grid-cols-3">
	{#each groups as group (group.title)}
		<section class="min-w-0">
			<h3 class="border-b border-border pb-2 mono-label text-muted-foreground">{group.title}</h3>
			<p class="mt-2 text-xs leading-relaxed text-muted-foreground">{group.hint}</p>
			<ul class="mt-3 flex flex-col gap-1">
				{#each group.items as item (item.tab)}
					<li>
						<a href={`/projects/${projectId}?tab=${item.tab}`} class="group flex items-start gap-3 rounded-[10px] border border-transparent px-3 py-2.5 transition-colors hover:border-border hover:bg-muted/60">
							<span class="min-w-0 flex-1">
								<span class="block text-sm font-medium">{item.label}</span>
								<span class="mt-0.5 block text-xs leading-relaxed text-muted-foreground">{item.desc}</span>
							</span>
							<ChevronRight class="mt-1 size-3.5 flex-none text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-foreground" />
						</a>
					</li>
				{/each}
			</ul>
		</section>
	{/each}
</div>
