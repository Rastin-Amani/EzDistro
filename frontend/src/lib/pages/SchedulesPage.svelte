<script lang="ts">
	import { onDestroy } from "svelte";
	import { RefreshCw, PenLine, Upload, Clock, ChevronRight } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { getPage } from "$lib/api";
	import { router } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { listOf, toInt, locDt } from "$lib/format";

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage("/schedules");
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load automation.";
			}
		} finally {
			if (showSpinner) stopLoading();
		}
	}

	$effect(() => {
		void router.url;
		void load();
	});
	const off = onRefresh(() => void load(false));
	onDestroy(off);

	let rows = $derived(listOf<Record<string, any>>(ctx?.rows));
	let counts = $derived<Record<string, number>>(ctx?.counts ?? {});
	let heartbeat = $derived<Record<string, any> | null>(ctx?.heartbeat ?? null);

	const timer = setInterval(() => void load(false), 30000);
	onDestroy(() => clearInterval(timer));

	const KINDS: Record<string, { label: string; tone: string }> = {
		index: { label: "Refresh website content", tone: "bg-primary/10 text-primary" },
		write: { label: "Write articles", tone: "bg-warning/10 text-warning" },
		publish: { label: "Publish articles", tone: "bg-success/10 text-success" },
	};
	const STATE_TONES: Record<string, { label: string; class: string }> = {
		late: { label: "Overdue", class: "bg-destructive/10 text-destructive" },
		due: { label: "Due now", class: "bg-warning/15 text-warning" },
		scheduled: { label: "Enabled", class: "bg-success/12 text-success" },
		paused: { label: "Paused", class: "bg-secondary text-secondary-foreground" },
		inactive: { label: "Website paused", class: "bg-secondary text-secondary-foreground" },
		unscheduled: { label: "No next run", class: "bg-secondary text-secondary-foreground" },
	};

	type Group = { id: string; name: string; rows: Record<string, any>[] };
	let groups = $derived.by(() => {
		const map = new Map<string, Group>();
		for (const r of rows) {
			const id = String(r.project_id || "");
			if (!map.has(id)) map.set(id, { id, name: String(r.project_name || "Website"), rows: [] });
			map.get(id)!.rows.push(r);
		}
		return Array.from(map.values());
	});

	function kindMeta(r: Record<string, any>) {
		const known = KINDS[String(r.kind)];
		if (known) return known;
		return { label: String(r.kind_label || r.kind || "—"), tone: "bg-muted text-muted-foreground" };
	}

	function stateMeta(state: string) {
		return STATE_TONES[state] ?? { label: state, class: "bg-secondary text-secondary-foreground" };
	}

	function readinessText(r: Record<string, any>): string {
		if (r.state === "paused" || r.state === "inactive") {
			return "Nothing will run until this is enabled.";
		}
		const rd = r.readiness as Record<string, any> | null | undefined;
		if (rd && rd.state === "ready") {
			if (r.kind === "write") return `Next article: ${rd.subject ?? ""}`;
			if (r.kind === "publish") return `Next to publish: ${rd.subject ?? ""}`;
			return `Refresh ${rd.count ?? 0} saved website pages.`;
		}
		if (rd && rd.state === "off") {
			return "Automatic publishing is off. Enable it in website setup.";
		}
		if (rd && rd.state === "idle") {
			if (r.kind === "write") return "Add ideas to the content plan before writing can start.";
			if (r.kind === "publish") return "Waiting for an article that meets your publishing requirements.";
			return "Import your website content first.";
		}
		return "";
	}
</script>

<PageHeader title="Automation" subtitle="What runs next, what is paused, and what is waiting for content." eyebrow="Scheduled work">
	<Button variant="ghost" size="sm" href="/jobs">View activity</Button>
</PageHeader>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-4" aria-busy="true">
		<div class="h-16 rounded-xl border border-border bg-card"></div>
		<div class="h-40 rounded-xl border border-border bg-card"></div>
		<div class="h-40 rounded-xl border border-border bg-card"></div>
	</div>
{:else}
	<div id="schedules-live" class="flex flex-col gap-4">
		{#if heartbeat?.failed}
			<div class="rounded-xl border border-warning/30 bg-warning/10 px-4 py-3 text-sm text-warning">
				{toInt(heartbeat.failed)} automatic tasks could not start at the last check.
			</div>
		{/if}
		{#if toInt(counts.late) > 0}
			<div class="rounded-xl border border-warning/30 bg-warning/10 px-4 py-3 text-sm text-warning" role="status">
				{toInt(counts.late)} tasks are overdue. Ask your administrator to check the background service.
			</div>
		{/if}
		{#if !heartbeat && rows.length}
			<div class="rounded-xl border border-warning/30 bg-warning/10 px-4 py-3 text-sm text-warning">
				No automation check has been recorded yet. Ask your administrator to check the background service.
			</div>
		{/if}

		{#if rows.length}
			<div class="flex flex-wrap items-baseline justify-between gap-3 border-b border-border pb-3">
				<h2 class="mono-label text-muted-foreground">Website routines</h2>
				<p class="text-sm text-muted-foreground">
					<strong class="font-mono tabular-nums text-success">{toInt(counts.active)}</strong> enabled
					<span class="text-muted-foreground/40" aria-hidden="true">·</span>
					<strong class="font-mono tabular-nums text-foreground/70">{toInt(counts.paused) + toInt(counts.inactive)}</strong> paused
				</p>
			</div>

			{#each groups as group (group.id)}
				<section class="grid gap-4 lg:grid-cols-[15rem_minmax(0,1fr)] lg:gap-6">
					<div class="min-w-0 self-start">
						<div class="flex items-center gap-2.5">
							<span class="grid size-8 flex-none place-items-center rounded-[10px] bg-muted text-xs font-bold uppercase text-muted-foreground" aria-hidden="true">
								{group.name.slice(0, 1)}
							</span>
							<h2 class="min-w-0 break-words text-[0.9375rem] font-bold tracking-[-0.015em]">{group.name}</h2>
						</div>
						<Button variant="ghost" size="sm" href={`/projects/${group.id}?tab=settings`} class="mt-2 -ms-2 text-muted-foreground">
							Edit routine
							<ChevronRight class="size-3.5 opacity-50" />
						</Button>
					</div>

					<div class="surface min-w-0 overflow-hidden">
						<ul class="divide-y divide-border">
							{#each group.rows as r (r.id)}
								{@const km = kindMeta(r)}
								{@const sm = stateMeta(String(r.state))}
								<li class="flex flex-wrap items-start gap-x-4 gap-y-3 px-5 py-4">
									<span class="grid size-9 flex-none place-items-center rounded-[10px] {km.tone}" aria-hidden="true">
										{#if r.kind === "index"}
											<RefreshCw class="size-4" strokeWidth={1.7} />
										{:else if r.kind === "write"}
											<PenLine class="size-4" strokeWidth={1.7} />
										{:else if r.kind === "publish"}
											<Upload class="size-4" strokeWidth={1.7} />
										{:else}
											<Clock class="size-4" strokeWidth={1.7} />
										{/if}
									</span>

									<div class="min-w-0 flex-1">
										<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
											<h3 class="text-sm font-semibold">{km.label}</h3>
											<Badge variant="secondary" class={sm.class}>{sm.label}</Badge>
										</div>
										<p class="mt-0.5 font-mono text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
											{r.interval_label}
										</p>
										<div class="mt-1.5 text-sm leading-relaxed text-muted-foreground">
											<p>{readinessText(r)}</p>
										</div>
									</div>

									<div class="w-full shrink-0 sm:w-40 sm:text-end">
										<p class="text-xs font-medium text-foreground/70">Next check: {r.next_label}</p>
										{#if r.next_at}
											<p class="mt-0.5 text-[0.7rem] tabular-nums text-muted-foreground">{locDt(r.next_at)}</p>
										{/if}
									</div>
								</li>
							{/each}
						</ul>
					</div>
				</section>
			{/each}
		{:else}
			<section class="rounded-xl border border-border bg-card">
				<div class="p-6 sm:p-8">
					<Empty icon={false} title="Choose what to automate" hint="Open a website’s setup to schedule writing, publishing, or content refreshes.">
						{#snippet children()}
							<Button size="sm" href="/projects">Choose a website</Button>
						{/snippet}
					</Empty>
				</div>
			</section>
		{/if}
	</div>
{/if}
