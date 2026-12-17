<script lang="ts">
	import { ArrowRight, Activity, Clock, PlugZap, Settings2 } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { toInt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let p = $derived<Record<string, any>>((ctx.projects && ctx.projects[0]) || ctx.project || {});
	let stages = $derived([
		{ label: "Ideas to write", value: toInt(p.planned), tab: "topics", bar: "bg-muted-foreground/40", note: "Waiting in your content plan" },
		{ label: "Articles being written", value: toInt(p.writing), tab: "articles", bar: "bg-primary", note: "Currently in progress" },
		{ label: "Ready to review or publish", value: toInt(p.review), tab: "articles", bar: "bg-warning", note: "Waiting for your decision" },
		{ label: "Published articles", value: toInt(p.published), tab: "articles", bar: "bg-success", note: "Live on your website" },
	]);
	let stageMax = $derived(Math.max(1, ...stages.map((s) => s.value)));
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

<div class="flex flex-col gap-5">
	<div class="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
		<div class="flex min-w-0 flex-col gap-5">
			<section class="surface relative overflow-hidden">
				<div class="pointer-events-none absolute inset-0 paper-glow opacity-80" aria-hidden="true"></div>
				<div class="relative flex flex-col items-start gap-4 p-6 sm:p-7">
					<p class="flex items-center gap-2 mono-label text-muted-foreground">
						<span class="size-1.5 rounded-full bg-primary shadow-[0_0_0_4px_color-mix(in_oklab,var(--primary)_16%,transparent)]" aria-hidden="true"></span>
						Next action
					</p>
					<h2 class="max-w-xl text-2xl font-extrabold leading-tight tracking-[-0.035em] sm:text-[1.75rem]">{next.title}</h2>
					<p class="max-w-lg text-sm leading-relaxed text-muted-foreground sm:text-[0.9375rem]">{next.body}</p>
					<Button href={next.href} size="sm" class="mt-1">
						{next.cta}
						<ArrowRight class="size-3.5" />
					</Button>
				</div>
			</section>

			<section>
				<div class="mb-3 flex items-baseline justify-between gap-3 border-b border-border pb-2.5">
					<h2 class="mono-label text-muted-foreground">Content at each stage</h2>
					<span class="text-xs text-muted-foreground">Created on this website</span>
				</div>
				<dl class="grid grid-cols-2 gap-3 sm:grid-cols-4">
					{#each stages as stage (stage.label)}
						{@const share = stage.value ? Math.max(Math.round((stage.value / stageMax) * 100), 4) : 0}
						<a
							href={`/projects/${projectId}?tab=${stage.tab}`}
							class="group flex min-w-0 flex-col rounded-[14px] border border-border bg-card p-4 shadow-[var(--shadow-card)] transition-[border-color,box-shadow,transform] duration-150 hover:-translate-y-0.5 hover:border-primary/30 hover:shadow-[var(--shadow-raised)]"
						>
							<dt class="text-[0.7rem] font-medium leading-snug text-muted-foreground">{stage.label}</dt>
							<dd class="order-first mb-2 text-[1.85rem] font-black leading-none tracking-[-0.045em] tabular-nums">{stage.value}</dd>
							<span class="mt-3 flex h-1.5 w-full overflow-hidden rounded-full bg-muted" aria-hidden="true">
								<span class={`h-full rounded-full transition-[width] duration-700 ease-out ${stage.bar}`} style={`width: ${share}%`}></span>
							</span>
							<dd class="mt-2 truncate text-[0.68rem] text-muted-foreground">{stage.note}</dd>
						</a>
					{/each}
				</dl>
			</section>
		</div>

		<aside class="surface self-start overflow-hidden">
			<div class="border-b border-border px-5 py-4">
				<h2 class="flex items-center gap-2.5 text-sm font-bold tracking-[-0.01em]">
					<span class="h-3.5 w-1 flex-none rounded-full bg-primary" aria-hidden="true"></span>
					Website controls
				</h2>
			</div>
			<ul class="flex flex-col p-2">
				{#each controls as c (c.label)}
					<li>
						<a
							href={c.href}
							class="group flex items-center gap-3 rounded-[12px] p-3 transition-colors hover:bg-muted/60"
						>
							<span class="grid size-9 flex-none place-items-center rounded-[10px] border border-border bg-muted/45 text-foreground/70 transition-colors group-hover:border-primary/25 group-hover:bg-primary/10 group-hover:text-primary" aria-hidden="true">
								<c.icon class="size-4" strokeWidth={1.7} />
							</span>
							<span class="min-w-0 flex-1">
								<strong class="block truncate text-sm font-semibold">{c.label}</strong>
								<span class="mt-0.5 block truncate text-xs text-muted-foreground">{c.hint}</span>
							</span>
							<ArrowRight class="size-3.5 flex-none text-muted-foreground/50 transition-all group-hover:translate-x-0.5 group-hover:text-primary" aria-hidden="true" />
						</a>
					</li>
				{/each}
			</ul>
			<p class="border-t border-border bg-muted/25 px-5 py-3.5 text-xs leading-relaxed text-muted-foreground">
				Counts cover content created here. Search traffic and Google rankings are not measured on this page.
			</p>
		</aside>
	</div>
</div>
