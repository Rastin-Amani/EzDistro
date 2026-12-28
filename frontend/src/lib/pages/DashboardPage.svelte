<script lang="ts">
	import { onDestroy } from "svelte";
	import { Activity, ArrowRight, CalendarClock, ChevronDown, Clock, Globe } from "@lucide/svelte";
	import { Badge } from "$lib/components/ui/badge";
	import { Button } from "$lib/components/ui/button";
	import * as Collapsible from "$lib/components/ui/collapsible";
	import { getPage, getPartial } from "$lib/api";
	import { onRefresh, setShellContext } from "$lib/store.svelte";
	import { router } from "$lib/router.svelte";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { listOf, toInt } from "$lib/format";

	let ctx = $state<Record<string, any> | null>(null);
	let stats = $state<Record<string, any> | null>(null);
	let failedState = $state<"loading" | "ready" | "not_found" | "error">("loading");
	let liveOpen = $state(false);
	let requestSeq = 0;

	async function load() {
		const seq = ++requestSeq;
		const env = await getPage("/dashboard" + router.search);
		if (seq !== requestSeq) return;
		if (env.kind === "template") {
			ctx = env.context ?? {};
			setShellContext(ctx);
		} else if (env.kind === "not_found") {
			failedState = "not_found";
		} else if (env.kind === "error") {
			failedState = "error";
		}
	}

	async function loadStats(silent = true) {
		const env = await getPartial("/dashboard/partial/stats", silent);
		if (env.kind === "template" && env.context?.stats) stats = env.context.stats;
	}

	$effect(() => {
		void router.url;
		void load();
		void loadStats(true);
	});

	const offRefresh = onRefresh(() => {
		void load();
		void loadStats(true);
	});
	onDestroy(offRefresh);

	const interval = setInterval(() => void loadStats(true), 8000);
	onDestroy(() => clearInterval(interval));

	let projects = $derived(listOf<Record<string, any>>(ctx?.project_overviews));
	let planned = $derived(projects.reduce((a, p) => a + toInt(p.planned), 0));
	let writing = $derived(projects.reduce((a, p) => a + toInt(p.writing), 0));
	let review = $derived(projects.reduce((a, p) => a + toInt(p.review), 0));
	let published = $derived(projects.reduce((a, p) => a + toInt(p.published), 0));
	let attention = $derived(projects.reduce((a, p) => a + toInt(p.attention), 0));
	let total = $derived(planned + writing + review + published);

	let stages = $derived([
		{ label: "Planned", value: planned, note: "ideas to write", dot: "bg-muted-foreground/50" },
		{ label: "Writing", value: writing, note: "articles in progress", dot: "bg-primary" },
		{ label: "Ready", value: review, note: "to review or publish", dot: "bg-warning" },
		{ label: "Published", value: published, note: "articles published", dot: "bg-success" },
	]);

	let attentionProjects = $derived(
		[...projects]
			.filter((p) => toInt(p.attention) || toInt(p.review) || toInt(p.planned))
			.sort(
				(a, b) =>
					toInt(b.attention) - toInt(a.attention) ||
					toInt(b.review) - toInt(a.review) ||
					toInt(b.planned) - toInt(a.planned),
			),
	);

	let statsStages = $derived(
		stats
			? [
					{ label: "Ideas to write", value: toInt(stats.topics_planned), dot: "bg-muted-foreground/50" },
					{ label: "Being written", value: toInt(stats.articles_writing), dot: "bg-primary" },
					{ label: "Ready for review", value: toInt(stats.articles_review), dot: "bg-warning" },
					{ label: "Live on your site", value: toInt(stats.articles_published), dot: "bg-success" },
				]
			: [],
	);

	function narrative(p: Record<string, any>): string {
		if (toInt(p.attention))
			return `${p.attention} ${toInt(p.attention) === 1 ? "task" : "tasks"} could not finish.`;
		if (toInt(p.review))
			return `${p.review} ${toInt(p.review) === 1 ? "article" : "articles"} ready to review or publish.`;
		return `${p.planned} ${toInt(p.planned) === 1 ? "idea" : "ideas"} waiting to be written.`;
	}

	function narrativeHref(p: Record<string, any>): string {
		if (toInt(p.attention)) return `/jobs?project=${p.id}&status=failed`;
		if (toInt(p.review)) return `/projects/${p.id}?tab=articles`;
		return `/projects/${p.id}?tab=topics`;
	}

	function narrativeCta(p: Record<string, any>): string {
		if (toInt(p.attention)) return "Check activity";
		if (toInt(p.review)) return "Review articles";
		return "Open content plan";
	}
</script>

<PageHeader title="Overview" subtitle="Content progress and the decisions that need you.">
	<Button href="/projects" variant="outline" size="sm">
		<Globe class="size-3.5" />
		Manage websites
	</Button>
</PageHeader>

{#if failedState === "error" && !ctx}
	<div class="surface p-5 text-sm" role="alert">
		<p class="font-semibold">Could not load your overview.</p>
		<p class="mt-1 text-muted-foreground">Check your connection and try again.</p>
		<Button variant="outline" size="sm" class="mt-4" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-5" aria-busy="true">
		<div class="h-40 rounded-xl border border-border bg-card"></div>
		<div class="h-72 rounded-xl border border-border bg-card"></div>
	</div>
{:else}
	<div class="flex flex-col gap-6">
		<section class="surface overflow-hidden" aria-labelledby="content-progress-title">
			<div class="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1.5 border-b border-border px-5 py-3.5 sm:px-6">
				<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
					<h2 id="content-progress-title" class="text-base font-semibold tracking-[-0.015em]">Content pipeline</h2>
					<p class="text-xs text-muted-foreground">Production totals, not traffic or rankings</p>
				</div>
				<p class="text-xs text-muted-foreground">
					<span class="font-semibold tabular-nums text-foreground">{total}</span> items across
					<span class="font-semibold tabular-nums text-foreground">{projects.length}</span>
					{projects.length === 1 ? "website" : "websites"}
				</p>
			</div>
			<ol class="grid grid-cols-2 gap-px bg-border lg:grid-cols-4">
				{#each stages as stage (stage.label)}
					<li class="flex min-w-0 flex-col bg-card px-5 py-4 sm:px-6 sm:py-5">
						<span class="flex items-center gap-2 text-xs font-medium text-muted-foreground">
							<span class={`size-1.5 flex-none rounded-full ${stage.dot}`} aria-hidden="true"></span>
							{stage.label}
						</span>
						<span class="mt-2 text-[1.85rem] font-bold leading-none tracking-[-0.04em] tabular-nums sm:text-[2.05rem]">{stage.value}</span>
						<span class="mt-1.5 text-xs text-muted-foreground">{stage.note}</span>
					</li>
				{/each}
			</ol>
		</section>

		<div class="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_16rem]">
			<section class="surface min-w-0 overflow-hidden" aria-labelledby="attention-title">
				<div class="flex items-baseline justify-between gap-3 border-b border-border px-5 py-3.5 sm:px-6">
					<h2 id="attention-title" class="text-sm font-semibold tracking-[-0.01em]">Needs your attention</h2>
					<span class="text-xs tabular-nums text-muted-foreground">
						{attention ? `${attention} project ${attention === 1 ? "task" : "tasks"} failed` : "All clear"}
					</span>
				</div>
				<ul class="divide-y divide-border">
					{#each attentionProjects as p (p.id)}
						{@const urgent = toInt(p.attention) > 0}
						<li class="flex flex-wrap items-center gap-x-4 gap-y-2.5 px-5 py-3.5 transition-colors hover:bg-muted/35 sm:px-6">
							<span
								class="grid size-9 flex-none place-items-center rounded-lg border border-border bg-muted/40 text-xs font-bold uppercase text-foreground"
								aria-hidden="true"
							>
								{String(p.name || "?").slice(0, 1)}
							</span>
							<div class="min-w-0 flex-1">
								<h3 class="truncate text-sm font-semibold tracking-[-0.008em]">
									<a href={`/projects/${p.id}?tab=overview`} class="rounded-sm underline-offset-4 hover:underline">{p.name}</a>
								</h3>
								<p class="mt-0.5 flex items-center gap-1.5 text-xs leading-relaxed text-muted-foreground">
									{#if urgent}<span class="size-1.5 flex-none rounded-full bg-warning" aria-hidden="true"></span>{/if}
									{narrative(p)}
								</p>
							</div>
							<Button variant="outline" size="sm" href={narrativeHref(p)} class="flex-none bg-card">
								{narrativeCta(p)}
								<ArrowRight class="size-3.5" />
							</Button>
						</li>
					{:else}
						<li class="p-5 sm:p-6">
							<Empty
								title={projects.length ? "Nothing waiting for your attention" : "Your first website starts here"}
								hint={projects.length
									? "Open a website to explore new ideas or check work in progress."
									: "Add your website, connect your services, and start planning content."}
							>
								<Button size="sm" href="/projects">{projects.length ? "Explore websites" : "Add website"}</Button>
							</Empty>
						</li>
					{/each}
				</ul>
			</section>

			<aside class="surface min-w-0 overflow-hidden" aria-labelledby="behind-title">
				<div class="border-b border-border px-5 py-3.5">
					<h2 id="behind-title" class="text-sm font-semibold tracking-[-0.01em]">Behind the scenes</h2>
				</div>
				<div class="flex flex-col p-1.5">
					<a href="/jobs" class="group flex items-start gap-3 rounded-lg px-3 py-2.5 transition-colors hover:bg-muted/60">
						<CalendarClock class="mt-0.5 size-4 flex-none text-muted-foreground" strokeWidth={1.75} aria-hidden="true" />
						<span class="min-w-0 flex-1">
							<strong class="block text-sm font-medium">Activity</strong>
							<span class="mt-0.5 block text-xs leading-relaxed text-muted-foreground">
								{attention ? `${attention} ${attention === 1 ? "task" : "tasks"} to check` : "See what ran and what finished"}
							</span>
						</span>
						<ArrowRight class="mt-1 size-3.5 flex-none text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
					</a>
					<a href="/schedules" class="group flex items-start gap-3 rounded-lg px-3 py-2.5 transition-colors hover:bg-muted/60">
						<Clock class="mt-0.5 size-4 flex-none text-muted-foreground" strokeWidth={1.75} aria-hidden="true" />
						<span class="min-w-0 flex-1">
							<strong class="block text-sm font-medium">Automation</strong>
							<span class="mt-0.5 block text-xs leading-relaxed text-muted-foreground">See what runs next</span>
						</span>
						<ArrowRight class="mt-1 size-3.5 flex-none text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
					</a>
				</div>
			</aside>
		</div>

		{#if stats}
			<section class="surface overflow-hidden">
				<Collapsible.Root bind:open={liveOpen}>
					<Collapsible.Trigger class="flex w-full items-center gap-3 px-5 py-3.5 text-left transition-colors hover:bg-muted/30 sm:px-6">
						<Activity class="size-4 flex-none text-muted-foreground" strokeWidth={1.75} aria-hidden="true" />
						<span class="min-w-0 flex-1">
							<span class="flex flex-wrap items-center gap-2 text-sm font-semibold tracking-[-0.01em]">
								System health
								{#if toInt(stats.jobs_failed)}
									<Badge variant="secondary" class="border-warning/25 bg-warning/10 text-warning">
										{stats.jobs_failed} failed jobs
									</Badge>
								{/if}
							</span>
							<span class="mt-0.5 block text-xs text-muted-foreground">All failed jobs, workers, queue and connections · updates every 8 seconds</span>
						</span>
						<ChevronDown
							class={`size-4 flex-none text-muted-foreground transition-transform duration-200 ${liveOpen ? "rotate-180" : ""}`}
							aria-hidden="true"
						/>
					</Collapsible.Trigger>
					<Collapsible.Content>
						<div class="border-t border-border px-5 py-4 sm:px-6">
							<dl class="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
								{#each statsStages as stage (stage.label)}
									<div class="min-w-0">
										<dt class="flex items-center gap-2 text-xs text-muted-foreground">
											<span class={`size-1.5 flex-none rounded-full ${stage.dot}`} aria-hidden="true"></span>
											{stage.label}
										</dt>
										<dd class="mt-1.5 text-2xl font-bold leading-none tracking-[-0.03em] tabular-nums">{stage.value}</dd>
									</div>
								{/each}
							</dl>

							<dl class="mt-4 grid grid-cols-1 gap-x-8 border-t border-border pt-1 sm:grid-cols-2">
								<div class="flex items-center justify-between gap-3 border-b border-border py-2.5">
									<dt class="text-xs text-muted-foreground">Work waiting to start</dt>
									<dd class="text-xs font-semibold tabular-nums">{stats.jobs_pending}</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-2.5">
									<dt class="text-xs text-muted-foreground">Work happening now</dt>
									<dd class="text-xs font-semibold tabular-nums">{toInt(stats.jobs_running) + toInt(stats.jobs_retrying)}</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-2.5">
									<dt class="text-xs text-muted-foreground">Work that needs attention</dt>
									<dd class="text-xs font-semibold tabular-nums">{stats.jobs_failed}</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-2.5">
									<dt class="text-xs text-muted-foreground">Your site content</dt>
									<dd class="text-end text-xs">
										<span class="font-semibold tabular-nums">{stats.indexing_ok} up to date</span>
										<span class="ms-2 text-muted-foreground">{stats.indexing_failed} need checking</span>
									</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-2.5">
									<dt class="text-xs text-muted-foreground">Connected services</dt>
									<dd class="text-end text-xs">
										<span class="font-semibold tabular-nums">{stats.provider_healthy} working</span>
										<span class="ms-2 text-muted-foreground">{stats.provider_unhealthy} need attention</span>
									</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-2.5">
									<dt class="text-xs text-muted-foreground">Problems</dt>
									<dd>
										<a href="/failed" class="text-xs font-semibold tabular-nums text-destructive underline-offset-4 hover:underline">
											{stats.jobs_failed} · See what needs fixing
										</a>
									</dd>
								</div>
								<div class="flex items-center justify-between gap-3 py-2.5 sm:col-span-2">
									<dt class="text-xs text-muted-foreground">Automation</dt>
									<dd>
										<a href="/schedules" class="text-xs font-semibold tabular-nums text-primary underline-offset-4 hover:underline">
											{stats.workers_active} active workers · View automation
										</a>
									</dd>
								</div>
							</dl>
						</div>
					</Collapsible.Content>
				</Collapsible.Root>
			</section>
		{/if}
	</div>
{/if}
