<script lang="ts">
	import { onDestroy } from "svelte";
	import { ArrowLeft, Download, RefreshCw, LoaderCircle, Play, X } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Badge } from "$lib/components/ui/badge";
	import { Checkbox } from "$lib/components/ui/checkbox";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import { act, getPage, getPartial, runAction, isErrorEnvelope } from "$lib/api";
	import { router, navigate } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading, emitRefresh } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, locDt, locInt, toInt, toOptions } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { projectId, runId }: { projectId: string; runId: string } = $props();

	let ctx = $state<Record<string, any> | null>(null);
	let tabCtx = $state<Record<string, any>>({});
	let tabLoading = $state(false);
	let loadError = $state("");
	let seq = 0;
	let pollTimer: ReturnType<typeof setTimeout> | null = null;

	let activeTab = $state("keywords");
	let params = $state<Record<string, string>>({});

	const TABS = ["keywords", "serp", "competitors", "clusters", "gaps", "opportunities"];
	const TAB_LABELS: Record<string, string> = {
		keywords: "Keywords",
		serp: "SERP",
		competitors: "Competitors",
		clusters: "Clusters",
		gaps: "Content gaps",
		opportunities: "Opportunities",
	};
	const STAGES: [string, string][] = [
		["validate", "Validation"],
		["wordpress_sync", "WordPress sync"],
		["keyword_collection", "Keyword ideas"],
		["competitor_crawl", "Competitors"],
		["serp", "SERP"],
		["clustering", "Clustering"],
		["gaps", "Content gaps"],
		["opportunities", "Opportunities"],
		["finalize", "Finalize"],
	];
	const GAP_LABELS: Record<string, string> = {
		competitor_only: "Competitor only",
		under_served: "Under-served",
		expansion: "Expansion",
		update: "Update",
		supporting: "Supporting",
		you_only: "You only",
		both: "Both",
	};

	async function load(showSpinner = true, tabOverride?: string) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		const sp = new URLSearchParams(router.search);
		const tab = tabOverride || sp.get("tab") || "keywords";
		activeTab = TABS.includes(tab) ? tab : "keywords";
		try {
			const env = await getPage(`/projects/${projectId}/research/${runId}?tab=${encodeURIComponent(activeTab)}`);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				tabCtx = { ...ctx };
				params = {};
				loadError = "";
				schedulePoll();
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load this research run.";
			} else if (env.kind === "not_found") {
				loadError = "Research run not found.";
			}
		} finally {
			if (showSpinner) stopLoading();
		}
	}

	async function loadTab(tab: string, nextParams: Record<string, string> = params) {
		tabLoading = true;
		const qs = new URLSearchParams();
		for (const [k, v] of Object.entries(nextParams)) if (v !== "" && v != null) qs.set(k, String(v));
		const env = await getPartial(`/projects/${projectId}/research/${runId}/tab/${tab}${qs.toString() ? `?${qs}` : ""}`);
		tabLoading = false;
		if (env.kind === "template") {
			params = nextParams;
			tabCtx = { ...tabCtx, ...(env.context ?? {}) };
		}
	}

	function switchTab(tab: string) {
		activeTab = tab;
		params = {};
		void loadTab(tab, {});
		navigate(`/projects/${projectId}/research/${runId}?tab=${encodeURIComponent(tab)}`, { replace: true });
	}

	function applyParams(patch: Record<string, string>) {
		const next: Record<string, string> = { ...params, ...patch, page: "1" };
		for (const key of Object.keys(next)) if (next[key] === "") delete next[key];
		void loadTab(activeTab, next);
	}

	const offRefresh = onRefresh(() => {
		void load(false);
	});
	onDestroy(() => {
		offRefresh();
		if (pollTimer) clearTimeout(pollTimer);
	});

	$effect(() => {
		void router.path;
		void load();
	});

	function schedulePoll() {
		if (pollTimer) clearTimeout(pollTimer);
		const st = String(ctx?.run?.status || "");
		if (st === "pending" || st === "running") {
			pollTimer = setTimeout(() => void pollStatus(), 5000);
		}
	}

	async function pollStatus() {
		const env = await getPartial(`/projects/${projectId}/research/${runId}/status`, true);
		if (env.kind === "template" && env.context?.run) {
			const prevStatus = String(ctx?.run?.status || "");
			const nextRun = env.context.run;
			if (ctx) ctx = { ...ctx, run: nextRun, logs: env.context.logs ?? ctx.logs };
			if (String(nextRun.status) !== prevStatus) {
				await load(false);
				if (isErrorEnvelope(env)) return;
			} else {
				schedulePoll();
			}
		} else {
			schedulePoll();
		}
	}

	let project = $derived<Record<string, any>>(ctx?.project ?? { id: projectId, name: "" });
	let run = $derived<Record<string, any>>(ctx?.run ?? {});
	let running = $derived(["pending", "running"].includes(String(run.status)));
	let failed = $derived(["failed", "cancelled"].includes(String(run.status)));
	let ga = $derived(new URLSearchParams(router.search).get("ga") || "");
	let currentStageIdx = $derived(STAGES.findIndex(([key]) => key === String(run.currentStage || "")));
	let currentStageLabel = $derived(currentStageIdx >= 0 ? STAGES[currentStageIdx][1] : "");

	function stageState(i: number): "done" | "failed" | "active" | "pending" {
		if (run.status === "completed") return "done";
		if (failed && i === currentStageIdx) return "failed";
		if (currentStageIdx >= 0 && i < currentStageIdx) return "done";
		if (i === currentStageIdx) return "active";
		return "pending";
	}

	let metrics = $derived.by(() => {
		const out: { label: string; value: number }[] = [];
		const counts = run.counts ?? {};
		for (const [stage, values] of Object.entries(counts)) {
			const stageLabel = String(stage).replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
			if (values && typeof values === "object" && !Array.isArray(values)) {
				for (const [k, v] of Object.entries(values as Record<string, unknown>)) {
					if (typeof v === "number") out.push({ label: `${stageLabel} · ${k.replaceAll("_", " ")}`, value: v });
				}
			} else if (typeof values === "number") {
				out.push({ label: stageLabel, value: values });
			}
		}
		return out;
	});

	async function cancelRun() {
		const ok = await confirmDialog({ title: "Cancel this research run?", confirmLabel: "Cancel run", destructive: true });
		if (!ok) return;
		await act(`/projects/${projectId}/research/${runId}/cancel`, {});
	}
	async function resumeRun() {
		await act(`/projects/${projectId}/research/${runId}/resume`, {});
	}

	// ── Keyword detail ──────────────────────────────────────────────
	let kwDetail = $state<Record<string, any> | null>(null);
	let kwBusy = $state("");
	async function openKeyword(metricId: string) {
		kwBusy = "detail";
		const env = await getPartial(`/projects/${projectId}/research/${runId}/keywords/${metricId}`);
		kwBusy = "";
		if (env.kind === "template") kwDetail = env.context ?? {};
	}
	async function refreshSerp(metricId: string) {
		kwBusy = "serp";
		await act(`/projects/${projectId}/research/${runId}/keywords/${metricId}/serp`, {});
		kwBusy = "";
		await openKeyword(metricId);
	}

	// ── Filter inputs ───────────────────────────────────────────────
	let kwQ = $state("");
	let kwMin = $state("");
	let kwCluster = $state("");
	let serpQ = $state("");
	let compQ = $state("");
	let compStatus = $state("");
	let clusterQ = $state("");
	let clusterStatus = $state("");
	let gapType = $state("");
	let ideaAction = $state("");
	let ideaStatus = $state("proposed");

	$effect(() => {
		// Sync local filters from tab context when the tab changes or reloads.
		kwQ = String(tabCtx.q ?? "");
		kwMin = String(tabCtx.min_volume || "");
		kwCluster = String(tabCtx.cluster || "");
		serpQ = String(activeTab === "serp" ? tabCtx.q ?? "" : "");
		compQ = String(activeTab === "competitors" ? tabCtx.q ?? "" : "");
		compStatus = String(tabCtx.status ?? "");
		clusterQ = String(activeTab === "clusters" ? tabCtx.q ?? "" : "");
		clusterStatus = String(activeTab === "clusters" ? tabCtx.status ?? "" : "");
		gapType = String(tabCtx.gap_type ?? "");
		ideaAction = String(tabCtx.action ?? "");
		ideaStatus = String(activeTab === "opportunities" ? tabCtx.status ?? "proposed" : "");
	});

	let kwRows = $derived(listOf<Record<string, any>>(tabCtx.rows));
	let kwStats = $derived<Record<string, any>>(tabCtx.stats ?? {});
	let kwClusters = $derived(toOptions(listOf<Record<string, any>>(tabCtx.clusters).map((c) => ({ value: String(c.id), label: String(c.name) }))));
	let clusterOptions = $derived([{ value: "", label: "All clusters" }, ...kwClusters]);

	// ── Selections ─────────────────────────────────────────────────
	let selectedIdeas = $state<Set<string>>(new Set());
	let selectedClusters = $state<Set<string>>(new Set());

	async function ideaActionSingle(idea: Record<string, any>, action: string) {
		if (action === "reject") {
			const ok = await confirmDialog({ title: "Reject this opportunity?", confirmLabel: "Reject", destructive: true });
			if (!ok) return;
		}
		await act(`/projects/${projectId}/research/${runId}/opportunities/${idea.id}/action`, { action });
	}
	async function ideaBulk(action: string, all = false) {
		if (!all && !selectedIdeas.size) {
			toast.error("Select at least one opportunity first.");
			return;
		}
		if (action === "reject") {
			const ok = await confirmDialog({ title: all ? "Reject every proposed opportunity?" : "Reject the selected opportunities?", confirmLabel: "Reject", destructive: true });
			if (!ok) return;
		}
		const payload: Record<string, any> = { action };
		if (all) payload.all = "1";
		else payload.idea_id = Array.from(selectedIdeas);
		const env = await act(`/projects/${projectId}/research/${runId}/opportunities/bulk`, payload);
		if (!isErrorEnvelope(env)) selectedIdeas = new Set();
	}
	async function clusterActionSingle(cluster: Record<string, any>, action: string) {
		await act(`/projects/${projectId}/research/${runId}/clusters/${cluster.id}/action`, { action });
	}
	async function clusterBulk(action: string, all = false) {
		if (!all && !selectedClusters.size) {
			toast.error("Select at least one cluster first.");
			return;
		}
		if (action === "reject") {
			const ok = await confirmDialog({ title: all ? "Reject every proposed cluster?" : "Reject the selected clusters?", confirmLabel: "Reject", destructive: true });
			if (!ok) return;
		}
		const payload: Record<string, any> = { action };
		if (all) payload.all = "1";
		else payload.cluster_id = Array.from(selectedClusters);
		const env = await act(`/projects/${projectId}/research/${runId}/clusters/bulk`, payload);
		if (!isErrorEnvelope(env)) selectedClusters = new Set();
	}

	function toggleSet(set: Set<string>, id: string): Set<string> {
		const next = new Set(set);
		if (next.has(id)) next.delete(id);
		else next.add(id);
		return next;
	}
</script>

<header class="mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-4 motion-safe:animate-rise">
	<div class="min-w-0">
		<p class="mono-label flex items-center gap-2 text-muted-foreground">
			<span class="h-px w-4 bg-primary" aria-hidden="true"></span>{project.name}
		</p>
		<div class="mt-1.5 flex flex-wrap items-center gap-3">
			<h1 class="text-[clamp(1.6rem,1.3rem+1.2vw,2.4rem)] font-extrabold leading-[1.05] tracking-[-0.035em]">{run.name || "Research run"}</h1>
			<StatusBadge status={run.status} />
		</div>
		<p class="mt-2 max-w-2xl text-sm leading-relaxed text-muted-foreground">
			{run.targeting?.locale || "en"}{#if run.targeting?.country} · {run.targeting.country}{/if}{#if run.targeting?.network} · {run.targeting.network === "GOOGLE_SEARCH" ? "Google Search" : "Search + partners"}{/if}{#if run.config?.clustering} · clustering: {run.config.clustering}{/if}{#if run.researchType === "import"} · imported file{/if}
		</p>
	</div>
	<div class="flex flex-wrap items-center gap-1.5">
		<Button variant="ghost" size="sm" href={`/projects/${projectId}?tab=research`}><ArrowLeft class="size-4" /> All runs</Button>
		<a class="inline-flex h-8 items-center gap-1 rounded-[10px] px-2.5 text-xs font-medium hover:bg-muted" href={`/projects/${projectId}/research/${runId}/opportunities.csv`} download data-native>
			<Download class="size-3.5" /> Export CSV
		</a>
		<a class="inline-flex h-8 items-center gap-1 rounded-[10px] px-2.5 text-xs font-medium hover:bg-muted" href={`/projects/${projectId}/research/${runId}/keywords.csv`} download data-native>
			Keywords CSV
		</a>
		{#if running}
			<Button variant="ghost" size="sm" class="text-destructive hover:text-destructive" onclick={cancelRun}>Cancel</Button>
		{:else if failed}
			<Button size="sm" onclick={resumeRun}><Play class="size-3.5" /> Continue from last step</Button>
		{/if}
		<Button variant="ghost" size="icon-sm" onclick={() => void load(false)} aria-label="Reload run"><RefreshCw class={`size-4 ${tabLoading ? "animate-spin" : ""}`} /></Button>
	</div>
</header>

{#if ga}
	<div class={`mb-4 rounded-[10px] border px-4 py-2.5 text-sm ${ga === "connected" ? "border-success/30 bg-success/5 text-success" : "border-warning/30 bg-warning/5 text-warning"}`}>
		{#if ga === "connected"}Google Ads connected.
		{:else if ga === "unconfigured"}Google Ads OAuth is not configured for this project yet.
		{:else if ga === "denied"}Google Ads access was denied.
		{:else}Google Ads connection failed. Try again.{/if}
	</div>
{/if}

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-4" aria-busy="true">
		<div class="h-24 rounded-xl bg-muted"></div>
		<div class="h-16 rounded-xl border border-border bg-card"></div>
		<div class="h-72 rounded-xl border border-border bg-card"></div>
	</div>
{:else}
	<!-- Progress card -->
	<section class="surface mb-4 overflow-hidden">
		<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<h2 class="mono-label text-muted-foreground">Progress</h2>
			<div class="flex items-center gap-2 text-xs">
				{#if running}
					<span class="inline-flex items-center gap-1.5 font-semibold">
						<span class="size-1.5 rounded-full bg-primary motion-safe:animate-pulse" aria-hidden="true"></span>
						{currentStageLabel || "Starting"}
					</span>
				{:else}
					<span class="font-semibold">{currentStageLabel || "—"}</span>
				{/if}
				<span class="tabular-nums text-muted-foreground">{toInt(run.progress)}%</span>
			</div>
		</div>
		<div class="flex flex-col gap-4 p-5">
			<div class="h-2 overflow-hidden rounded-full bg-muted">
				<div class="h-full rounded-full bg-primary transition-all duration-500" style={`width: ${Math.min(100, Math.max(0, toInt(run.progress)))}%`}></div>
			</div>
			<ol class="flex flex-wrap gap-x-5 gap-y-2" aria-label="Research stages">
				{#each STAGES as [key, label], i (key)}
					{@const st = stageState(i)}
					<li class="flex items-center gap-2 text-xs" aria-current={st === "active" ? "step" : undefined}>
						<span class={`size-2.5 shrink-0 rounded-full ${st === "done" ? "bg-success" : st === "failed" ? "bg-destructive" : st === "active" ? "bg-primary motion-safe:animate-pulse" : "bg-muted"}`} aria-hidden="true"></span>
						<span class={st === "active" || st === "failed" ? "font-semibold" : "text-muted-foreground"}>{label}</span>
					</li>
				{/each}
			</ol>
			{#if metrics.length}
				<div class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
					{#each metrics as m (m.label)}
						<div class="rounded-[10px] border border-border bg-muted/30 px-3 py-2">
							<p class="truncate text-[0.7rem] text-muted-foreground">{m.label}</p>
							<p class="mt-0.5 text-lg font-bold tabular-nums">{locInt(m.value)}</p>
						</div>
					{/each}
				</div>
			{/if}
			<p class="text-xs text-muted-foreground">
				{#if running}Running in the background — progress updates every second. You can leave this page.
				{:else if run.status === "completed"}Finished{#if run.created} · started {locDt(run.created)}{/if}
				{:else}{run.status}{#if run.created} · started {locDt(run.created)}{/if}{/if}
			</p>
			{#if run.errorMessage}
				<div class="rounded-[10px] border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">{run.errorMessage}</div>
			{/if}
			{#if listOf(run.logs).length}
				<details class="border-t border-border pt-3">
					<summary class="cursor-pointer select-none text-xs text-muted-foreground">Activity log · {listOf(run.logs).length}</summary>
					<ul class="mt-2 max-h-56 space-y-1 overflow-y-auto text-xs">
						{#each listOf<Record<string, any>>(run.logs) as entry, i (i)}
							<li class="flex items-start gap-2">
								<span class="shrink-0 tabular-nums text-muted-foreground">{locDt(entry.created)}</span>
								<Badge variant="secondary" class="shrink-0 text-[0.65rem]">{entry.eventType}</Badge>
								<span>{entry.message}</span>
							</li>
						{/each}
					</ul>
				</details>
			{/if}
		</div>
	</section>

	<!-- Tab nav -->
	<nav class="mb-4 flex gap-1 overflow-x-auto border-b border-border [scrollbar-width:none] [&::-webkit-scrollbar]:hidden" aria-label="Research tabs">
		{#each listOf<string>(ctx.tabs).length ? listOf<string>(ctx.tabs) : TABS as t (t)}
			<button
				type="button"
				class={`whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium transition-colors ${activeTab === t ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground"}`}
				aria-current={activeTab === t ? "page" : undefined}
				onclick={() => switchTab(t)}
			>
				{TAB_LABELS[t] ?? t}
			</button>
		{/each}
	</nav>

	{#if kwDetail}
		{@const metric = kwDetail.metric ?? {}}
		{@const keyword = kwDetail.keyword ?? {}}
		{@const volumes = listOf<Record<string, any>>(kwDetail.volumes)}
		{@const maxVolume = Number(kwDetail.max_volume ?? 0)}
		<section class="surface mb-4 overflow-hidden">
			<div class="flex items-start justify-between gap-3 border-b border-border px-5 py-3.5">
				<div>
					<h3 class="text-sm font-semibold">{keyword.displayKeyword || keyword.normalizedKeyword || "Keyword"}</h3>
					<p class="mt-0.5 text-xs text-muted-foreground">
						{metric.competition || "—"} paid competition · index {toInt(metric.competitionIndex)}{#if kwDetail.cluster} · cluster {kwDetail.cluster.name}{/if}{#if metric.intent} · {metric.intent}{/if}
					</p>
				</div>
				<Button variant="ghost" size="icon-sm" onclick={() => (kwDetail = null)} aria-label="Close keyword detail"><X class="size-4" /></Button>
			</div>
			<div class="grid grid-cols-1 gap-4 p-5 md:grid-cols-2">
				<div class="flex flex-col gap-4">
					<div class="grid grid-cols-3 gap-3">
						<div>
							<p class="text-xs text-muted-foreground">Avg monthly searches</p>
							<p class="text-lg font-semibold tabular-nums">{locInt(metric.avgMonthlySearches)}</p>
							<p class="text-[0.7rem] text-muted-foreground">Google Ads</p>
						</div>
						<div>
							<p class="text-xs text-muted-foreground">Avg CPC</p>
							<p class="text-sm">{#if metric.averageCpcMicros}{Number(metric.averageCpcMicros / 1000000).toFixed(2)} {metric.currencyCode}{:else}—{/if}</p>
						</div>
						<div>
							<p class="text-xs text-muted-foreground">Top of page bid</p>
							<p class="text-xs">
								{#if metric.lowTopOfPageBidMicros}{Number(metric.lowTopOfPageBidMicros / 1000000).toFixed(2)}{:else}—{/if}
								– {#if metric.highTopOfPageBidMicros}{Number(metric.highTopOfPageBidMicros / 1000000).toFixed(2)}{:else}—{/if} {metric.currencyCode}
							</p>
						</div>
					</div>
					<p class="text-xs text-muted-foreground">Google Ads competition reflects <b>paid advertising</b> competition. It is not organic ranking difficulty.</p>
					{#if volumes.length}
						<div>
							<p class="mb-1 text-xs text-muted-foreground">Monthly search volume (source observations)</p>
							<div class="flex h-16 items-end gap-1">
								{#each volumes as v (v.id)}
									{@const h = Math.round((100 * Number(v.monthlySearches || 0)) / Math.max(1, maxVolume))}
									<div class="flex-1 rounded-t-sm bg-primary/40" style={`height: ${Math.max(2, h)}%`} title={`${v.year}-${String(v.month).padStart(2, "0")}: ${v.monthlySearches}`}></div>
								{/each}
							</div>
							<div class="mt-1 flex justify-between text-[0.7rem] text-muted-foreground"><span>{volumes[0]?.year}</span><span>{volumes[volumes.length - 1]?.year}</span></div>
						</div>
					{/if}
					<div>
						<p class="mb-1 text-xs text-muted-foreground">Existing content</p>
						{#if listOf<Record<string, any>>(kwDetail.articles).length}
							<ul class="space-y-1 text-xs">
								{#each listOf<Record<string, any>>(kwDetail.articles) as a (a.id)}
									<li><a class="text-primary hover:underline" href={`/projects/${projectId}/articles/${a.id}`}>{a.title}</a></li>
								{/each}
							</ul>
						{:else}
							<p class="text-xs text-muted-foreground">No existing content covers this query.</p>
						{/if}
					</div>
				</div>
				<div class="flex flex-col gap-2">
					<p class="text-xs text-muted-foreground">Search engine data</p>
					{#if kwDetail.observation}
						<p class="text-xs text-muted-foreground">Observed via {kwDetail.observation.provider} at {locDt(kwDetail.observation.observedAt)} · {toInt(kwDetail.observation.resultCount)} results</p>
						{#if listOf<Record<string, any>>(kwDetail.results).length}
							<ol class="space-y-1 text-xs">
								{#each listOf<Record<string, any>>(kwDetail.results).slice(0, 10) as r, i (i)}
									<li><span class="text-muted-foreground">{r.position}.</span> <a class="text-primary hover:underline" href={r.url} target="_blank" rel="noopener">{r.title || r.url}</a> <span class="text-muted-foreground">· {r.domain}</span></li>
								{/each}
							</ol>
						{/if}
						<Button variant="ghost" size="sm" class="self-start" onclick={() => refreshSerp(String(metric.id))} disabled={kwBusy === "serp"}>
							{#if kwBusy === "serp"}<LoaderCircle class="size-3.5 animate-spin" />{/if}
							Refresh SERP
						</Button>
					{:else}
						<p class="text-xs leading-relaxed text-muted-foreground">SERP data unavailable — live ranking positions, PAA and SERP features are not collected without a SERP provider. Opportunity scoring excludes SERP signals rather than estimating them.</p>
					{/if}
				</div>
			</div>
		</section>
	{/if}

	{#if activeTab === "keywords"}
		<div class="flex flex-col gap-4">
			<div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
				{@render stat("Keywords", kwStats.keywords ?? 0)}
				{@render stat("With volume", kwStats.keywords_with_volume ?? 0)}
				{@render stat("Total monthly volume", kwStats.total_monthly_volume ?? 0, true)}
				{@render stat("High paid competition", kwStats.high_ads_competition ?? 0)}
			</div>
			<form class="surface grid grid-cols-1 gap-3 p-4 sm:grid-cols-4" onsubmit={(e) => { e.preventDefault(); applyParams({ q: kwQ, min_volume: kwMin, cluster: kwCluster }); }}>
				<Input bind:value={kwQ} placeholder="Search keyword" aria-label="Search keyword" />
				<Input bind:value={kwMin} type="number" min="0" placeholder="Minimum monthly searches" aria-label="Minimum monthly searches" />
				<SelectField value={kwCluster} options={clusterOptions} onchange={(v) => (kwCluster = v)} />
				<div class="flex items-center gap-2">
					<Button type="submit" size="sm" disabled={tabLoading}>Apply</Button>
					<Button type="button" variant="ghost" size="sm" onclick={() => applyParams({ q: "", min_volume: "", cluster: "" })}>Reset</Button>
				</div>
			</form>
			<section class="surface overflow-hidden">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h3 class="mono-label text-muted-foreground">Keywords</h3>
					<span class="text-xs text-muted-foreground">{toInt(tabCtx.total)} keywords</span>
				</div>
				{#if kwRows.length}
					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
								<tr>
									<th class="px-3 py-2 font-medium">Keyword</th>
									<th class="px-3 py-2 text-end font-medium">Searches</th>
									<th class="px-3 py-2 font-medium">Paid comp.</th>
									<th class="px-3 py-2 text-end font-medium">Index</th>
									<th class="px-3 py-2 text-end font-medium">Avg CPC</th>
									<th class="px-3 py-2 font-medium">Intent</th>
									<th class="px-3 py-2 font-medium">Cluster</th>
									<th class="px-3 py-2"></th>
								</tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each kwRows as row, i (row.metric?.id ?? i)}
									{@const m = row.metric ?? {}}
									<tr class="transition-colors hover:bg-muted/30">
										<td class="px-3 py-2.5 text-sm">{row.text}</td>
										<td class="px-3 py-2.5 text-end text-sm tabular-nums">{locInt(m.avgMonthlySearches)}</td>
										<td class="px-3 py-2.5 text-xs">{m.competition || "—"}</td>
										<td class="px-3 py-2.5 text-end text-xs tabular-nums">{locInt(m.competitionIndex)}</td>
										<td class="px-3 py-2.5 text-end text-xs">{#if m.averageCpcMicros}{Number(m.averageCpcMicros / 1000000).toFixed(2)} {m.currencyCode}{:else}—{/if}</td>
										<td class="px-3 py-2.5 text-xs">{m.intent || "—"}</td>
										<td class="px-3 py-2.5 text-xs text-muted-foreground">{typeof row.cluster === "string" ? row.cluster : row.cluster?.name || "—"}</td>
										<td class="px-3 py-2.5 text-end"><Button variant="ghost" size="sm" class="h-7 px-2 text-xs" onclick={() => openKeyword(String(m.id))} disabled={kwBusy === "detail"}>Details</Button></td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
					{#if tabCtx.prev_url || tabCtx.next_url}
						<div class="flex items-center justify-between border-t border-border px-5 py-2.5 text-xs">
							{#if tabCtx.prev_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(Math.max(1, toInt(tabCtx.page, 1) - 1)) })}>Previous</Button>{:else}<span></span>{/if}
							<span class="text-muted-foreground">Page {toInt(tabCtx.page, 1)}</span>
							{#if tabCtx.next_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(toInt(tabCtx.page, 1) + 1) })}>Next</Button>{:else}<span></span>{/if}
						</div>
					{/if}
				{:else}
					<div class="p-4"><Empty title="No keywords yet" hint="Keyword data appears here once Google Ads collection finishes. Add keyword, URL or site seeds and start a run." /></div>
				{/if}
			</section>
		</div>

	{:else if activeTab === "serp"}
		<div class="flex flex-col gap-4">
			{#if !tabCtx.configured}
				<div class="rounded-[10px] border border-info/30 bg-info/5 px-4 py-3 text-sm leading-relaxed">
					<p class="font-medium">Research is running in Google Ads + site intelligence mode.</p>
					<p class="mt-1 text-xs text-muted-foreground">No paid SERP provider is configured, so live ranking positions, People Also Ask, featured snippets and related searches are simply not collected — nothing else changes. Connect a SERP provider in <a class="text-primary hover:underline" href={`/projects/${projectId}?tab=integrations`}>Connections</a> and re-run with a SERP budget.</p>
				</div>
			{:else if !listOf(tabCtx.queries).length}
				<div class="p-4"><Empty title="No SERP observations yet" hint="SERP collection has not run for this research yet, or the SERP budget was zero." /></div>
			{:else}
				<form class="surface flex flex-wrap items-end gap-3 p-4" onsubmit={(e) => { e.preventDefault(); applyParams({ q: serpQ }); }}>
					<div class="w-full sm:w-72"><Input bind:value={serpQ} placeholder="Search keyword" aria-label="Search keyword" /></div>
					<Button type="submit" size="sm" disabled={tabLoading}>Apply</Button>
				</form>
				<section class="surface overflow-hidden">
					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
								<tr><th class="px-3 py-2 font-medium">Keyword</th><th class="px-3 py-2 font-medium">Provider</th><th class="px-3 py-2 text-end font-medium">Results</th><th class="px-3 py-2 font-medium">Observed</th><th class="px-3 py-2"></th></tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each listOf<Record<string, any>>(tabCtx.queries) as row (row.id)}
									<tr class="transition-colors hover:bg-muted/30">
										<td class="px-3 py-2.5 text-sm">{row.keyword}</td>
										<td class="px-3 py-2.5 text-xs text-muted-foreground">{row.provider}</td>
										<td class="px-3 py-2.5 text-end text-xs tabular-nums">{locInt(row.resultCount)}</td>
										<td class="px-3 py-2.5 text-xs text-muted-foreground">{locDt(row.observedAt)}</td>
										<td class="px-3 py-2.5 text-end"><Button variant="ghost" size="sm" class="h-7 px-2 text-xs" onclick={() => openKeyword(String(row.id))}>Details</Button></td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
					{#if tabCtx.prev_url || tabCtx.next_url}
						<div class="flex items-center justify-between border-t border-border px-5 py-2.5 text-xs">
							{#if tabCtx.prev_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(Math.max(1, toInt(tabCtx.page, 1) - 1)) })}>Previous</Button>{:else}<span></span>{/if}
							<span class="text-muted-foreground">Page {toInt(tabCtx.page, 1)}</span>
							{#if tabCtx.next_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(toInt(tabCtx.page, 1) + 1) })}>Next</Button>{:else}<span></span>{/if}
						</div>
					{/if}
				</section>
				{#if tabCtx.count}<p class="text-xs text-muted-foreground">{toInt(tabCtx.count)} observed queries. SERP data is time-sensitive — refresh a keyword from its detail.</p>{/if}
			{/if}
		</div>

	{:else if activeTab === "competitors"}
		<div class="flex flex-col gap-4">
			<form class="surface grid grid-cols-1 gap-3 p-4 sm:grid-cols-4" onsubmit={(e) => { e.preventDefault(); applyParams({ q: compQ, status: compStatus }); }}>
				<Input bind:value={compQ} placeholder="Search domain or title" aria-label="Search domain or title" />
				<SelectField
					value={compStatus}
					options={[
						{ value: "", label: "All statuses" },
						{ value: "fetched", label: "Fetched" },
						{ value: "unchanged", label: "Unchanged" },
						{ value: "skipped", label: "Skipped" },
						{ value: "failed", label: "Failed" },
					]}
					onchange={(v) => (compStatus = v)}
				/>
				<Button type="submit" size="sm" class="justify-self-start" disabled={tabLoading}>Apply</Button>
			</form>
			<section class="surface overflow-hidden">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h3 class="mono-label text-muted-foreground">Competitor pages</h3>
					<span class="text-xs text-muted-foreground">{toInt(tabCtx.total)} pages</span>
				</div>
				{#if listOf<Record<string, any>>(tabCtx.pages).length}
					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
								<tr><th class="px-3 py-2 font-medium">Domain</th><th class="px-3 py-2 font-medium">Title</th><th class="px-3 py-2 font-medium">Type</th><th class="px-3 py-2 text-end font-medium">Words</th><th class="px-3 py-2 font-medium">Status</th><th class="px-3 py-2 font-medium">Fetched</th><th class="px-3 py-2"></th></tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each listOf<Record<string, any>>(tabCtx.pages) as p (p.id)}
									<tr class="align-top transition-colors hover:bg-muted/30">
										<td class="px-3 py-2.5 text-xs text-muted-foreground">{p.domain || "—"}</td>
										<td class="max-w-72 px-3 py-2.5 text-sm">
											{p.title || p.url}
											<a class="ms-1 text-xs text-muted-foreground hover:text-primary" href={p.url} target="_blank" rel="noopener">open</a>
										</td>
										<td class="px-3 py-2.5 text-xs">{p.contentType || "—"}</td>
										<td class="px-3 py-2.5 text-end text-xs tabular-nums">{locInt(p.wordCount)}</td>
										<td class="px-3 py-2.5"><StatusBadge status={p.status} /></td>
										<td class="whitespace-nowrap px-3 py-2.5 text-xs text-muted-foreground">{locDt(p.fetchedAt)}</td>
										<td class="px-3 py-2.5 text-end">
											{#if p.headings && (listOf(p.headings.h1).length || listOf(p.headings.h2).length || listOf(p.headings.h3).length)}
												<details class="relative text-end">
													<summary class="inline-flex cursor-pointer list-none rounded-[8px] px-2 py-1 text-xs font-medium hover:bg-muted">Headings</summary>
													<ul class="absolute end-0 z-30 mt-1 w-72 rounded-[10px] border border-border bg-card p-2 text-start text-xs shadow-lg">
														{#each listOf<string>(p.headings.h1).slice(0, 5) as h (h)}<li class="truncate">H1 · {h}</li>{/each}
														{#each listOf<string>(p.headings.h2).slice(0, 10) as h (h)}<li class="truncate">H2 · {h}</li>{/each}
														{#each listOf<string>(p.headings.h3).slice(0, 10) as h (h)}<li class="truncate">H3 · {h}</li>{/each}
													</ul>
												</details>
											{/if}
										</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
					{#if tabCtx.prev_url || tabCtx.next_url}
						<div class="flex items-center justify-between border-t border-border px-5 py-2.5 text-xs">
							{#if tabCtx.prev_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(Math.max(1, toInt(tabCtx.page, 1) - 1)) })}>Previous</Button>{:else}<span></span>{/if}
							<span class="text-muted-foreground">Page {toInt(tabCtx.page, 1)}</span>
							{#if tabCtx.next_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(toInt(tabCtx.page, 1) + 1) })}>Next</Button>{:else}<span></span>{/if}
						</div>
					{/if}
				{:else}
					<div class="p-4"><Empty title="No competitor pages yet" hint="Add competitor domains or URLs as seeds. Competitor analysis works without any paid competitor database." /></div>
				{/if}
			</section>
		</div>

	{:else if activeTab === "clusters"}
		{@const counts = tabCtx.counts ?? {}}
		{@const clusters = listOf<Record<string, any>>(tabCtx.clusters)}
		<div class="flex flex-col gap-4">
			<div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
				{@render stat("Clusters", counts.total ?? clusters.length)}
				{@render stat("Proposed", counts.proposed ?? 0)}
				{@render stat("Accepted", counts.accepted ?? 0)}
				{@render stat("Rejected", counts.rejected ?? 0)}
			</div>
			<form class="surface grid grid-cols-1 gap-3 p-4 sm:grid-cols-4" onsubmit={(e) => { e.preventDefault(); applyParams({ q: clusterQ, status: clusterStatus }); }}>
				<Input bind:value={clusterQ} placeholder="Search cluster" aria-label="Search cluster" />
				<SelectField
					value={clusterStatus}
					options={[
						{ value: "", label: "All clusters" },
						{ value: "proposed", label: "Proposed" },
						{ value: "accepted", label: "Accepted" },
						{ value: "rejected", label: "Rejected" },
					]}
					onchange={(v) => (clusterStatus = v)}
				/>
				<Button type="submit" size="sm" class="justify-self-start" disabled={tabLoading}>Apply</Button>
			</form>
			<section class="surface overflow-hidden">
				<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h3 class="mono-label text-muted-foreground">Topic clusters</h3>
					<span class="text-xs text-muted-foreground">{clusters.length} clusters</span>
				</div>
				{#if clusters.length}
					<div class="flex flex-wrap items-center gap-2 border-b border-border px-4 py-3">
						<Button variant="ghost" size="sm" onclick={() => clusterBulk("accept", true)}>Accept all proposed</Button>
						<Button size="sm" onclick={() => clusterBulk("accept")} disabled={!selectedClusters.size}>Accept selected</Button>
						<Button variant="ghost" size="sm" class="text-destructive hover:text-destructive" onclick={() => clusterBulk("reject")} disabled={!selectedClusters.size}>Reject selected</Button>
					</div>
					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
								<tr><th class="w-9 px-3 py-2"></th><th class="px-3 py-2 font-medium">Cluster</th><th class="px-3 py-2 text-end font-medium">Keywords</th><th class="px-3 py-2 font-medium">Method</th><th class="px-3 py-2 font-medium">Primary keyword</th><th class="px-3 py-2 font-medium">Decision</th><th class="px-3 py-2 font-medium">Sample queries</th><th class="px-3 py-2"></th></tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each clusters as c (c.id)}
									{@const decision = c.status || "proposed"}
									<tr class="transition-colors hover:bg-muted/30">
										<td class="px-3 py-2.5">
											{#if decision === "proposed"}
												<Checkbox checked={selectedClusters.has(String(c.id))} onCheckedChange={() => (selectedClusters = toggleSet(selectedClusters, String(c.id)))} aria-label={`Select ${c.name}`} />
											{/if}
										</td>
										<td class="px-3 py-2.5 text-sm">{c.name}</td>
										<td class="px-3 py-2.5 text-end text-xs tabular-nums">{toInt(c.size)}</td>
										<td class="px-3 py-2.5 text-xs text-muted-foreground">{c.method || "—"}</td>
										<td class="px-3 py-2.5 text-xs text-muted-foreground">{c.primaryKeyword || "—"}</td>
										<td class="px-3 py-2.5"><StatusBadge status={decision} /></td>
										<td class="max-w-56 truncate px-3 py-2.5 text-xs text-muted-foreground">{listOf(c.meta?.sample).join(", ")}</td>
										<td class="whitespace-nowrap px-3 py-2.5 text-end">
											{#if decision === "proposed"}
												<Button size="xs" onclick={() => clusterActionSingle(c, "accept")}>Accept</Button>
												<Button variant="ghost" size="xs" class="text-destructive hover:text-destructive" onclick={() => clusterActionSingle(c, "reject")}>Reject</Button>
											{:else}
												<Button variant="ghost" size="xs" onclick={() => clusterActionSingle(c, "reset")}>Reset</Button>
											{/if}
										</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{:else}
					<div class="p-4"><Empty title="No clusters yet" hint="Clustering runs after keyword collection. It groups keywords by intent so opportunities map to topics, not to keyword variations." /></div>
				{/if}
			</section>
		</div>

	{:else if activeTab === "gaps"}
		{@const byType = tabCtx.by_type ?? {}}
		<div class="flex flex-col gap-4">
			<div class="flex flex-wrap gap-2">
				{#each Object.entries(byType) as [key, count] (key)}
					<Badge variant="secondary">{GAP_LABELS[key] ?? key} · {toInt(count)}</Badge>
				{/each}
			</div>
			<form class="surface flex flex-wrap items-end gap-3 p-4" onsubmit={(e) => { e.preventDefault(); applyParams({ gap_type: gapType }); }}>
				<div class="w-56">
					<SelectField
						value={gapType}
						options={[{ value: "", label: "All gap types" }, ...Object.entries(GAP_LABELS).map(([value, label]) => ({ value, label }))]}
						onchange={(v) => (gapType = v)}
					/>
				</div>
				<Button type="submit" size="sm" disabled={tabLoading}>Apply</Button>
			</form>
			<section class="surface overflow-hidden">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h3 class="mono-label text-muted-foreground">Content gaps</h3>
					<span class="text-xs text-muted-foreground">{toInt(tabCtx.total)} gaps</span>
				</div>
				{#if listOf<Record<string, any>>(tabCtx.gaps).length}
					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
								<tr><th class="px-3 py-2 font-medium">Type</th><th class="px-3 py-2 font-medium">Topic / keyword</th><th class="px-3 py-2 text-end font-medium">Demand</th><th class="px-3 py-2 text-end font-medium">Competitors</th><th class="px-3 py-2 text-end font-medium">You</th><th class="px-3 py-2 text-end font-medium">Score</th></tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each listOf<Record<string, any>>(tabCtx.gaps) as g, i (i)}
									<tr class="transition-colors hover:bg-muted/30">
										<td class="px-3 py-2.5"><Badge variant="secondary" class="text-[0.65rem]">{GAP_LABELS[String(g.gapType)] ?? g.gapType}</Badge></td>
										<td class="px-3 py-2.5 text-sm">{g.keyword || "—"}</td>
										<td class="px-3 py-2.5 text-end text-xs tabular-nums">{locInt(g.demand)}</td>
										<td class="px-3 py-2.5 text-end text-xs tabular-nums">{locInt(g.competitorCoverage)}</td>
										<td class="px-3 py-2.5 text-end text-xs tabular-nums">{locInt(g.yourCoverage)}</td>
										<td class="px-3 py-2.5 text-end text-sm tabular-nums">{g.score ? Math.round(Number(g.score)) : 0}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
					{#if tabCtx.prev_url || tabCtx.next_url}
						<div class="flex items-center justify-between border-t border-border px-5 py-2.5 text-xs">
							{#if tabCtx.prev_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(Math.max(1, toInt(tabCtx.page, 1) - 1)) })}>Previous</Button>{:else}<span></span>{/if}
							<span class="text-muted-foreground">Page {toInt(tabCtx.page, 1)}</span>
							{#if tabCtx.next_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(toInt(tabCtx.page, 1) + 1) })}>Next</Button>{:else}<span></span>{/if}
						</div>
					{/if}
				{:else}
					<div class="p-4"><Empty title="No content gaps computed yet" hint="Gap analysis compares your indexed content against competitor content and the keyword universe. It needs either competitors or existing content to compare." /></div>
				{/if}
			</section>
		</div>

	{:else if activeTab === "opportunities"}
		{@const summary = tabCtx.summary ?? {}}
		{@const ideas = listOf<Record<string, any>>(tabCtx.ideas)}
		<div class="flex flex-col gap-4">
			<div class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
				{@render stat("Total", summary.total ?? 0)}
				{@render stat("Generate", summary.generate ?? 0)}
				{@render stat("Update", summary.update ?? 0)}
				{@render stat("Expand", summary.expand ?? 0)}
				{@render stat("Support", summary.support ?? 0)}
				{@render stat("Rejected", summary.reject ?? 0)}
			</div>
			<form class="surface grid grid-cols-1 gap-3 p-4 sm:grid-cols-4" onsubmit={(e) => { e.preventDefault(); applyParams({ action: ideaAction, status: ideaStatus }); }}>
				<SelectField
					value={ideaAction}
					options={[
						{ value: "", label: "All actions" },
						{ value: "generate", label: "Generate" },
						{ value: "update", label: "Update" },
						{ value: "expand", label: "Expand" },
						{ value: "support", label: "Support" },
						{ value: "reject", label: "Reject" },
					]}
					onchange={(v) => (ideaAction = v)}
				/>
				<SelectField
					value={ideaStatus}
					options={[
						{ value: "proposed", label: "Proposed" },
						{ value: "accepted", label: "Accepted" },
						{ value: "roadmap", label: "Roadmap" },
						{ value: "rejected", label: "Rejected" },
						{ value: "", label: "All statuses" },
					]}
					onchange={(v) => (ideaStatus = v)}
				/>
				<Button type="submit" size="sm" class="justify-self-start" disabled={tabLoading}>Apply</Button>
			</form>
			<section class="surface overflow-hidden">
				<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h3 class="mono-label text-muted-foreground">Article opportunities</h3>
					<span class="text-xs text-muted-foreground">{toInt(tabCtx.total)} ideas</span>
				</div>
				{#if ideas.length}
					<div class="flex flex-wrap items-center gap-2 border-b border-border px-4 py-3">
						<Button size="sm" onclick={() => ideaBulk("accept", true)}>Add all to content plan</Button>
						<Button size="sm" onclick={() => ideaBulk("accept")} disabled={!selectedIdeas.size}>Add selected to plan</Button>
						<Button variant="ghost" size="sm" onclick={() => ideaBulk("roadmap")} disabled={!selectedIdeas.size}>Roadmap selected</Button>
						<Button variant="ghost" size="sm" class="text-destructive hover:text-destructive" onclick={() => ideaBulk("reject")} disabled={!selectedIdeas.size}>Reject selected</Button>
					</div>
					<ul class="divide-y divide-border">
						{#each ideas as idea (idea.id)}
							<li class="p-4">
								<div class="flex flex-wrap items-start justify-between gap-3">
									<div class="flex min-w-0 items-start gap-2.5">
										{#if idea.status === "proposed"}
											<div class="mt-1"><Checkbox checked={selectedIdeas.has(String(idea.id))} onCheckedChange={() => (selectedIdeas = toggleSet(selectedIdeas, String(idea.id)))} aria-label={`Select ${idea.title}`} /></div>
										{/if}
										<div class="min-w-0">
											<p class="text-sm font-medium">{idea.title}</p>
											<div class="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
												<Badge variant="secondary" class="text-[0.65rem]">{idea.action}</Badge>
												{#if idea.intent}<span>{idea.intent}</span>{/if}
												{#if idea.contentType}<span>· {idea.contentType}</span>{/if}
												{#if idea.searchVolume}<span>· {locInt(idea.searchVolume)} searches/mo</span>{/if}
												{#if idea.googleAdsCompetition}<span>· paid comp. {idea.googleAdsCompetition}</span>{/if}
												{#if idea.confidence}<span>· confidence {idea.confidence}</span>{/if}
											</div>
											{#if idea.primaryKeyword}<p class="mt-1 text-xs">Primary keyword: <span class="text-muted-foreground">{idea.primaryKeyword}</span></p>{/if}
										</div>
									</div>
									<div class="text-end">
										<p class="text-lg font-semibold tabular-nums">{idea.opportunityScore ? Math.round(Number(idea.opportunityScore)) : 0}</p>
										<p class="text-[0.7rem] text-muted-foreground">score</p>
									</div>
								</div>
								{#if idea.recommendedAngle || idea.uniqueValueProposition}
									<p class="mt-2 text-xs text-muted-foreground">{idea.uniqueValueProposition || ""}{#if idea.recommendedAngle} — {idea.recommendedAngle}{/if}</p>
								{/if}
								{#if idea.scoreComponents}
									<details class="mt-2 text-xs">
										<summary class="cursor-pointer text-muted-foreground">Why this score?</summary>
										<div class="mt-1 grid grid-cols-2 gap-x-4 sm:grid-cols-3">
											{#each Object.entries(idea.scoreComponents) as [key, value] (key)}
												{#if typeof value === "number"}
													<div class="flex items-center justify-between gap-2 border-b border-border py-0.5">
														<span class="text-muted-foreground">{key}</span><span class="tabular-nums">{Number(value).toFixed(2)}</span>
													</div>
												{/if}
											{/each}
										</div>
									</details>
								{/if}
								{#if idea.evidence}
									<details class="mt-2 text-xs">
										<summary class="cursor-pointer text-muted-foreground">Evidence / provenance</summary>
										<pre class="mt-1 overflow-x-auto rounded-[8px] bg-muted/50 p-2 text-[0.7rem] text-muted-foreground">{JSON.stringify(idea.evidence, null, 2)}</pre>
									</details>
								{/if}
								<div class="mt-2 flex flex-wrap items-center gap-1.5">
									{#if idea.status === "proposed"}
										<Button size="xs" onclick={() => ideaActionSingle(idea, "accept")}>Add to content plan</Button>
										<Button variant="ghost" size="xs" onclick={() => ideaActionSingle(idea, "roadmap")}>Add to roadmap</Button>
										<Button variant="ghost" size="xs" class="text-destructive hover:text-destructive" onclick={() => ideaActionSingle(idea, "reject")}>Reject</Button>
									{:else}
										<StatusBadge status={idea.status} />
										{#if idea.article}<Button variant="ghost" size="xs" href={`/projects/${projectId}/articles/${idea.article}`}>Open article</Button>{/if}
									{/if}
									{#if idea.canonicalExistingUrl}
										<a class="text-xs text-muted-foreground hover:text-primary" href={idea.canonicalExistingUrl} target="_blank" rel="noopener">existing page</a>
									{/if}
								</div>
							</li>
						{/each}
					</ul>
					{#if tabCtx.prev_url || tabCtx.next_url}
						<div class="flex items-center justify-between border-t border-border px-5 py-2.5 text-xs">
							{#if tabCtx.prev_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(Math.max(1, toInt(tabCtx.page, 1) - 1)) })}>Previous</Button>{:else}<span></span>{/if}
							<span class="text-muted-foreground">Page {toInt(tabCtx.page, 1)}</span>
							{#if tabCtx.next_url}<Button variant="ghost" size="sm" onclick={() => applyParams({ page: String(toInt(tabCtx.page, 1) + 1) })}>Next</Button>{:else}<span></span>{/if}
						</div>
					{/if}
				{:else}
					<div class="p-4"><Empty title="No opportunities yet" hint="Opportunities are generated after clustering and gap analysis, driven by your goal. Add a goal and re-run this research." /></div>
				{/if}
			</section>
		</div>
	{/if}
{/if}

{#snippet stat(label: string, value: unknown, intFormat = false)}
	<div class="surface min-w-0 p-4">
		<p class="mono-label text-[0.65rem] text-muted-foreground">{label}</p>
		<p class="mt-1 text-2xl font-extrabold tabular-nums">{intFormat ? locInt(value ?? 0) : toInt(value ?? 0)}</p>
	</div>
{/snippet}
