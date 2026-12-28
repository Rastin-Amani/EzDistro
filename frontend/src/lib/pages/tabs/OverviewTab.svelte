<script lang="ts">
	import { ArrowRight, Activity, Clock, PlugZap, Settings2 } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { toInt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let p = $derived<Record<string, any>>((ctx.projects && ctx.projects[0]) || ctx.project || {});
	let stages = $derived([
		{ label: "Ideas to write", value: toInt(p.planned), tab: "topics", dot: "bg-muted-foreground/50", note: "Waiting in your content plan" },
		{ label: "Articles being written", value: toInt(p.writing), tab: "articles", dot: "bg-primary", note: "Currently in progress" },
		{ label: "Ready to review or publish", value: toInt(p.review), tab: "articles", dot: "bg-warning", note: "Waiting for your decision" },
		{ label: "Published articles", value: toInt(p.published), tab: "articles", dot: "bg-success", note: "Live on your website" },
	]);
	let attention = $derived(toInt(p.attention));
	let review = $derived(toInt(p.review));
	let planned = $derived(toInt(p.planned));
	let next = $derived(
		attention
			? {
					title: `${attention} ${attention === 1 ? "task needs" : "tasks need"} another look`,
					body: "Check which tasks could not finish before starting more work.",
					cta: "Check activity",
					href: `/jobs?project=${projectId}&status=failed`,
				}
			: review
				? {
						title: `${review} ${review === 1 ? "article" : "articles"} ready for you`,
						body: "Read through your drafts and choose what is ready to publish.",
						cta: "Review articles",
						href: `/projects/${projectId}?tab=articles`,
					}
				: planned
					? {
							title: "Choose your next article",
							body: `You have ${planned} ${planned === 1 ? "idea" : "ideas"} in your content plan. Choose what to write next.`,
							cta: "Open content plan",
							href: `/projects/${projectId}?tab=topics`,
						}
					: {
							title: "Make room for your next idea",
							body: "Explore topics for your audience and add useful ideas to your content plan.",
							cta: "Find opportunities",
							href: `/projects/${projectId}?tab=research`,
						},
	);

	let controls = $derived([
		{ label: "Website setup", hint: "Connection, language and publishing rules", href: `/projects/${projectId}?tab=settings`, icon: Settings2 },
		{ label: "Connected services", hint: "AI models and integrations", href: `/projects/${projectId}?tab=integrations`, icon: PlugZap },
		{ label: "Website activity", hint: "Recent tasks for this site", href: `/jobs?project=${projectId}`, icon: Activity },
		{ label: "Automation", hint: "See what runs next", href: "/schedules", icon: Clock },
	]);
</script>

<div class="flex flex-col gap-6">
	<div class="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_17rem]">
		<div class="flex min-w-0 flex-col gap-6">
			<section class="surface overflow-hidden">
				<div class="flex flex-wrap items-center justify-between gap-4 px-5 py-5 sm:px-6 sm:py-6">
					<div class="min-w-0 max-w-xl">
						<h2 class="text-xl font-semibold leading-snug tracking-[-0.025em] sm:text-2xl">{next.title}</h2>
						<p class="mt-2 text-sm leading-relaxed text-muted-foreground">{next.body}</p>
					</div>
					<Button href={next.href} size="sm" class="flex-none">
						{next.cta}
						<ArrowRight class="size-3.5" />
					</Button>
				</div>
			</section>

			<section aria-labelledby="project-pipeline-title">
				<div class="mb-2.5 flex flex-wrap items-baseline justify-between gap-2">
					<h2 id="project-pipeline-title" class="text-sm font-semibold tracking-[-0.01em]">Content at each stage</h2>
					<span class="text-xs text-muted-foreground">Counts cover content created on this website</span>
				</div>
				<dl class="surface grid grid-cols-2 gap-px overflow-hidden bg-border sm:grid-cols-4">
					{#each stages as stage (stage.label)}
						<a href={`/projects/${projectId}?tab=${stage.tab}`} class="group flex min-w-0 flex-col bg-card px-4 py-4 transition-colors hover:bg-muted/40">
							<dt class="flex items-start gap-2 text-xs leading-snug text-muted-foreground">
								<span class={`mt-1 size-1.5 flex-none rounded-full ${stage.dot}`} aria-hidden="true"></span>
								{stage.label}
							</dt>
							<dd class="mt-2 text-2xl font-bold leading-none tracking-[-0.035em] tabular-nums">{stage.value}</dd>
							<dd class="mt-2 flex items-center justify-between gap-2 text-xs text-muted-foreground">
								<span class="truncate">{stage.note}</span>
								<ArrowRight class="size-3.5 flex-none opacity-0 transition-opacity group-hover:opacity-100" aria-hidden="true" />
							</dd>
						</a>
					{/each}
				</dl>
			</section>
		</div>

		<aside class="surface overflow-hidden" aria-labelledby="website-controls-title">
			<div class="border-b border-border px-4 py-3">
				<h2 id="website-controls-title" class="text-sm font-semibold tracking-[-0.01em]">Website controls</h2>
			</div>
			<ul class="flex flex-col p-1.5">
				{#each controls as c (c.label)}
					<li>
						<a href={c.href} class="group flex items-start gap-3 rounded-lg px-2.5 py-2.5 transition-colors hover:bg-muted/60">
							<c.icon class="mt-0.5 size-4 flex-none text-muted-foreground" strokeWidth={1.75} aria-hidden="true" />
							<span class="min-w-0 flex-1">
								<strong class="block text-sm font-medium">{c.label}</strong>
								<span class="mt-0.5 block text-xs leading-snug text-muted-foreground">{c.hint}</span>
							</span>
							<ArrowRight class="mt-1 size-3.5 flex-none text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
						</a>
					</li>
				{/each}
			</ul>
			<p class="border-t border-border px-4 py-3 text-xs leading-relaxed text-muted-foreground">
				Search traffic and rankings are not measured here.
			</p>
		</aside>
	</div>
</div>
