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
		{ label: "Planned", value: planned, note: "ideas to write", dot: "bg-muted-foreground/45", bar: "bg-muted-foreground/45" },
		{ label: "Writing", value: writing, note: "articles in progress", dot: "bg-primary", bar: "bg-primary" },
		{ label: "Ready", value: review, note: "to review or publish", dot: "bg-warning", bar: "bg-warning" },
		{ label: "Published", value: published, note: "articles published", dot: "bg-success", bar: "bg-success" },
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
					{ label: "Ideas to write", value: toInt(stats.topics_planned), color: "bg-muted-foreground/45", live: false },
					{ label: "Being written", value: toInt(stats.articles_writing), color: "bg-primary", live: true },
					{ label: "Ready for your review", value: toInt(stats.articles_review), color: "bg-warning", live: false },
					{ label: "Live on your site", value: toInt(stats.articles_published), color: "bg-success", live: false },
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

	function avatarTone(p: Record<string, any>): string {
		if (toInt(p.attention)) return "border-warning/25 bg-warning/10 text-warning";
		if (toInt(p.review)) return "border-primary/20 bg-primary/10 text-primary";
		return "border-border bg-muted/60 text-muted-foreground";
	}
</script>

<PageHeader
	title="Overview"
	subtitle="Your content progress and the decisions that need you."
	eyebrow="Across your websites"
>
	<Button href="/projects" variant="outline" size="sm">
		<Globe class="size-3.5" />
		Manage websites
	</Button>
</PageHeader>

{#if failedState === "error" && !ctx}
	<div class="surface p-6 text-sm">
		<p class="font-semibold">Could not load your overview.</p>
		<p class="mt-1 text-muted-foreground">Check your connection and try again.</p>
		<Button variant="outline" size="sm" class="mt-4" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="grid animate-pulse-soft gap-5" aria-busy="true">
		<div class="h-72 rounded-2xl border border-border bg-card"></div>
		<div class="grid gap-5 lg:grid-cols-3">
			<div class="h-72 rounded-2xl border border-border bg-card lg:col-span-2"></div>
			<div class="h-52 rounded-2xl border border-border bg-card"></div>
		</div>
	</div>
{:else}
	<div class="flex flex-col gap-5">
		<section class="surface overflow-hidden" aria-labelledby="content-progress-title">
			<div class="paper-glow flex flex-wrap items-end justify-between gap-x-8 gap-y-4 border-b border-border px-5 py-5 sm:px-7 sm:py-6">
				<div class="min-w-0">
					<p class="mono-label text-muted-foreground">Content pipeline</p>
					<h2 id="content-progress-title" class="mt-1.5 text-xl font-extrabold tracking-[-0.03em] sm:text-2xl">
						Everything in production
					</h2>
				</div>
				<div class="flex items-end gap-6">
					<div class="text-end">
						<p class="mono-label text-muted-foreground">Total</p>
						<p class="mt-1 text-2xl font-extrabold leading-none tracking-[-0.045em] tabular-nums sm:text-3xl">{total}</p>
					</div>
					<div class="border-s border-border ps-6 text-end">
						<p class="mono-label text-muted-foreground">Websites</p>
						<p class="mt-1 text-2xl font-extrabold leading-none tracking-[-0.045em] tabular-nums sm:text-3xl">{projects.length}</p>
					</div>
				</div>
			</div>
			<ol class="grid grid-cols-2 gap-px bg-border lg:grid-cols-4">
				{#each stages as stage (stage.label)}
					{@const share = total ? Math.round((stage.value / total) * 100) : 0}
					<li class="flex min-w-0 flex-col bg-card px-5 py-5 sm:px-6 sm:py-6">
						<span class="flex items-center justify-between gap-2">
							<span class="flex min-w-0 items-center gap-2">
								<span class={`size-1.5 flex-none rounded-full ${stage.dot} ${stage.label === "Writing" && stage.value ? "motion-safe:animate-pulse" : ""}`} aria-hidden="true"></span>
								<span class="truncate mono-label text-muted-foreground">{stage.label}</span>
							</span>
							<span class="font-mono text-[0.68rem] tabular-nums text-muted-foreground/70">{share}%</span>
						</span>
						<span class="mt-4 text-[2.4rem] font-black leading-[0.88] tracking-[-0.055em] tabular-nums sm:text-[2.75rem]">{stage.value}</span>
						<span class="mt-2.5 truncate text-xs text-muted-foreground sm:text-[0.8125rem]">{stage.note}</span>
						<span class="mt-5 flex h-1.5 w-full overflow-hidden rounded-full bg-muted" aria-hidden="true">
							<span
								class={`${stage.bar} h-full rounded-full transition-[width] duration-700 ease-out`}
								style={`width: ${stage.value ? Math.max(share, 3) : 0}%`}
							></span>
						</span>
					</li>
				{/each}
			</ol>
			<p class="flex items-center gap-2 border-t border-border bg-muted/25 px-5 py-3 text-xs text-muted-foreground sm:px-7">
				<span class="size-1 flex-none rounded-full bg-muted-foreground/50" aria-hidden="true"></span>
				Content production totals, not search traffic or ranking measurements.
			</p>
		</section>

		<div class="grid items-start gap-5 lg:grid-cols-3">
			<section class="surface min-w-0 overflow-hidden lg:col-span-2" aria-labelledby="attention-title">
				<div class="flex items-center justify-between gap-3 border-b border-border px-5 py-4 sm:px-6">
					<h2 id="attention-title" class="flex items-center gap-2.5 text-sm font-bold tracking-[-0.01em]">
						<span class="h-3.5 w-1 flex-none rounded-full bg-primary" aria-hidden="true"></span>
						Needs your attention
					</h2>
					<span class="font-mono text-[0.68rem] text-muted-foreground">By website</span>
				</div>
				<ul class="divide-y divide-border">
					{#each attentionProjects as p (p.id)}
						{@const urgent = toInt(p.attention) > 0}
						<li class="flex flex-wrap items-center gap-x-4 gap-y-3 px-5 py-4 transition-colors hover:bg-muted/35 sm:px-6">
							<span
								class={`grid size-10 flex-none place-items-center rounded-[11px] border text-sm font-extrabold uppercase shadow-[inset_0_1px_0_var(--card-highlight)] ${avatarTone(p)}`}
								aria-hidden="true"
							>
								{String(p.name || "?").slice(0, 1)}
							</span>
							<div class="min-w-0 flex-1">
								<h3 class="truncate text-sm font-bold tracking-[-0.01em]">{p.name}</h3>
								<p class="mt-0.5 text-[0.8125rem] leading-relaxed text-muted-foreground">{narrative(p)}</p>
							</div>
							<Button
								variant={urgent ? "default" : "outline"}
								size="sm"
								href={narrativeHref(p)}
								class="flex-none"
							>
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

			<aside class="min-w-0 self-start">
				<section class="surface overflow-hidden" aria-labelledby="behind-title">
					<div class="border-b border-border px-5 py-4">
						<h2 id="behind-title" class="flex items-center gap-2.5 text-sm font-bold tracking-[-0.01em]">
							<span class="h-3.5 w-1 flex-none rounded-full bg-primary" aria-hidden="true"></span>
							Behind the scenes
						</h2>
					</div>
					<div class="flex flex-col p-2">
						<a href="/jobs" class="group flex items-start gap-3 rounded-[12px] p-3 transition-colors hover:bg-muted/55">
							<span class="grid size-10 flex-none place-items-center rounded-[11px] border border-border bg-muted/45 text-foreground/70 transition-colors group-hover:border-primary/25 group-hover:bg-primary/10 group-hover:text-primary" aria-hidden="true">
								<CalendarClock class="size-[1.1rem]" strokeWidth={1.7} />
							</span>
							<span class="min-w-0 flex-1">
								<strong class="block text-sm font-semibold">Activity</strong>
								<span class="mt-0.5 block text-xs leading-relaxed text-muted-foreground">
									{attention ? `${attention} ${attention === 1 ? "task" : "tasks"} to check` : "See what ran and what finished"}
								</span>
							</span>
							<ArrowRight class="mt-1 size-3.5 flex-none text-muted-foreground/50 transition-all group-hover:translate-x-0.5 group-hover:text-primary" aria-hidden="true" />
						</a>
						<a href="/schedules" class="group flex items-start gap-3 rounded-[12px] p-3 transition-colors hover:bg-muted/55">
							<span class="grid size-10 flex-none place-items-center rounded-[11px] border border-border bg-muted/45 text-foreground/70 transition-colors group-hover:border-primary/25 group-hover:bg-primary/10 group-hover:text-primary" aria-hidden="true">
								<Clock class="size-[1.1rem]" strokeWidth={1.7} />
							</span>
							<span class="min-w-0 flex-1">
								<strong class="block text-sm font-semibold">Automation</strong>
								<span class="mt-0.5 block text-xs leading-relaxed text-muted-foreground">Know what happens next</span>
							</span>
							<ArrowRight class="mt-1 size-3.5 flex-none text-muted-foreground/50 transition-all group-hover:translate-x-0.5 group-hover:text-primary" aria-hidden="true" />
						</a>
					</div>
				</section>
			</aside>
		</div>

		{#if stats}
			<section class="surface overflow-hidden">
				<Collapsible.Root bind:open={liveOpen}>
					<Collapsible.Trigger class="flex min-h-[4.25rem] w-full items-center gap-3 px-5 py-4 text-left transition-colors hover:bg-muted/30 sm:px-6">
						<span class="grid size-10 flex-none place-items-center rounded-[11px] border border-border bg-muted/45 text-primary" aria-hidden="true">
							<Activity class="size-[1.1rem]" strokeWidth={1.8} />
						</span>
						<span class="min-w-0 flex-1">
							<span class="flex flex-wrap items-center gap-2 text-sm font-bold tracking-[-0.01em]">
								Is everything running?
								{#if toInt(stats.jobs_failed)}
									<Badge variant="secondary" class="border-destructive/15 bg-destructive/10 text-destructive">
										{stats.jobs_failed} failed
									</Badge>
								{/if}
							</span>
							<span class="mt-0.5 block text-xs text-muted-foreground">Worker, queue and connection health · updates every 8 seconds</span>
						</span>
						<ChevronDown
							class={`size-4 flex-none text-muted-foreground transition-transform duration-200 ${liveOpen ? "rotate-180" : ""}`}
							aria-hidden="true"
						/>
					</Collapsible.Trigger>
					<Collapsible.Content>
						<div class="border-t border-border p-5 sm:p-6">
							<div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
								{#each statsStages as stage (stage.label)}
									{@const maxv = Math.max(1, ...statsStages.map((s) => s.value))}
									{@const w = Math.max(stage.value ? Math.round((stage.value / maxv) * 100) : 0, stage.value && stage.value / maxv < 0.08 ? 8 : 0)}
									<div class="flex min-w-0 flex-col gap-2.5 rounded-xl border border-border bg-muted/20 p-4">
										<span class="flex items-center gap-2">
											<span class={`size-2 flex-none rounded-full ${stage.color} ${stage.live && stage.value ? "motion-safe:animate-pulse" : ""}`} aria-hidden="true"></span>
											<span class="truncate text-xs text-muted-foreground">{stage.label}</span>
										</span>
										<span class="text-[1.9rem] font-black leading-none tracking-[-0.045em] tabular-nums">{stage.value}</span>
										<span class="h-1.5 w-full overflow-hidden rounded-full bg-muted" aria-hidden="true">
											<i class={`${stage.color} block h-full rounded-full transition-[width] duration-700 ease-out`} style={`width: ${w}%`}></i>
										</span>
									</div>
								{/each}
							</div>

							<dl class="mt-3 grid grid-cols-1 gap-x-8 sm:grid-cols-2">
								<div class="flex items-center justify-between gap-3 border-b border-border py-3">
									<dt class="text-sm text-muted-foreground">Work waiting to start</dt>
									<dd class="font-semibold tabular-nums">{stats.jobs_pending}</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-3">
									<dt class="text-sm text-muted-foreground">Work happening now</dt>
									<dd class="font-semibold tabular-nums">{toInt(stats.jobs_running) + toInt(stats.jobs_retrying)}</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-3">
									<dt class="text-sm text-muted-foreground">Work that needs attention</dt>
									<dd class="font-semibold tabular-nums">{stats.jobs_failed}</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-3">
									<dt class="text-sm text-muted-foreground">Your site content</dt>
									<dd class="text-end text-sm">
										<span class="font-semibold text-success">{stats.indexing_ok} up to date</span>
										<span class="ms-2 text-warning">{stats.indexing_failed} needs checking</span>
									</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-3">
									<dt class="text-sm text-muted-foreground">Connected services</dt>
									<dd class="text-end text-sm">
										<span class="font-semibold text-success">{stats.provider_healthy} working</span>
										<span class="ms-2 text-warning">{stats.provider_unhealthy} need attention</span>
									</dd>
								</div>
								<div class="flex items-center justify-between gap-3 border-b border-border py-3">
									<dt class="text-sm text-muted-foreground">Problems</dt>
									<dd>
										<a href="/failed" class="font-semibold tabular-nums text-destructive hover:underline">{stats.jobs_failed} See what needs fixing</a>
									</dd>
								</div>
								<div class="flex items-center justify-between gap-3 py-3">
									<dt class="text-sm text-muted-foreground">Automation</dt>
									<dd>
										<a href="/schedules" class="font-semibold tabular-nums text-primary hover:underline">{stats.workers_active} active · View automation →</a>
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
