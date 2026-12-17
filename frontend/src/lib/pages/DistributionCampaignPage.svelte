<script lang="ts">
	import { onDestroy, onMount } from "svelte";
	import {
		ArrowLeft,
		RefreshCw,
		Play,
		Search,
		ExternalLink,
		ChevronDown,
		CircleAlert,
	} from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPage, isErrorEnvelope } from "$lib/api";
	import { router, navigate } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { listOf, locDt, toInt, toOptions } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { projectId, campaignId }: { projectId: string; campaignId: string } = $props();

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let busy = $state("");
	let seq = 0;
	let pollTimer: ReturnType<typeof setInterval> | null = null;

	const MODE_LABELS: Record<string, string> = {
		assist: "Assist",
		review_first: "Review first",
		automatic: "Automatic",
		manual: "Manual",
	};

	async function load(showSpinner = false) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage(`/projects/${projectId}/distribution/${campaignId}`);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load this campaign.";
			} else if (env.kind === "not_found") {
				loadError = "Campaign not found or access denied.";
			}
		} finally {
			if (showSpinner) stopLoading();
		}
	}

	$effect(() => {
		void router.url;
		void load(true);
	});

	const off = onRefresh(() => void load(false));
	onMount(() => {
		// Background planning/discovery jobs finish in the worker; refresh quietly.
		pollTimer = setInterval(() => {
			if (!busy && ctx) void load(false);
		}, 12000);
	});
	onDestroy(() => {
		off();
		if (pollTimer) clearInterval(pollTimer);
	});

	let project = $derived<Record<string, any>>(ctx?.project ?? { id: projectId, name: "" });
	let campaign = $derived<Record<string, any>>(ctx?.campaign ?? {});
	let opportunities = $derived(listOf<Record<string, any>>(ctx?.opportunities));
	let linksByPiece = $derived<Record<string, any[]>>(ctx?.links_by_piece ?? {});
	let counts = $derived<Record<string, number>>(ctx?.counts ?? {});
	let rec = $derived<Record<string, any>>(ctx?.recommendation ?? {});
	let summary = $derived<Record<string, any>>(ctx?.summary ?? {});
	let parasite = $derived(Boolean(ctx?.parasite));
	let coverage = $derived<Record<string, any>>(ctx?.parasite_coverage ?? {});
	let totals = $derived<Record<string, number>>(coverage.totals ?? {});
	let modes = $derived(toOptions(ctx?.parasite_modes));
	let targetPages = $derived(listOf<Record<string, any>>(campaign.targetPages));
	let sourceArticle = $derived<Record<string, any>>(ctx?.source_article ?? {});
	let sourceTopic = $derived<Record<string, any>>(ctx?.source_topic ?? {});
	let sourceUrl = $derived(String(ctx?.source_url || ""));
	let sourcePublished = $derived(Boolean(ctx?.source_published));

	let activeMode = $state("");
	$effect(() => {
		activeMode = String(campaign.mode || "review_first");
	});

	async function run(kind: string, fn: () => Promise<any>, reload = true) {
		if (busy) return;
		busy = kind;
		const env = await fn();
		busy = "";
		if (!isErrorEnvelope(env) && reload) await load(false);
	}

	async function changeMode(mode: string) {
		activeMode = mode;
		await run("mode", () =>
			act(`/projects/${projectId}/parasite/${campaignId}/mode`, { mode }),
		);
	}

	function openPiece(o: Record<string, any>) {
		navigate(`/projects/${projectId}/distribution/${campaignId}/opportunities/${o.id}`);
	}

	const COUNT_LABELS: Record<string, string> = {
		suggested: "Suggested",
		preparing: "Preparing",
		ready: "Ready",
		scheduled: "Scheduled",
		publishing: "Publishing",
		published: "Published",
		failed: "Failed",
		dismissed: "Dismissed",
		pending: "Pending",
	};
</script>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load(true)}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-4" aria-busy="true">
		<div class="h-20 rounded-xl bg-muted"></div>
		<div class="h-32 rounded-xl border border-border bg-card"></div>
		<div class="h-64 rounded-xl border border-border bg-card"></div>
	</div>
{:else}
	<header class="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
		<div class="min-w-0">
			<a
				class="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-primary"
				href={`/projects/${projectId}?tab=distribution`}
			>
				<ArrowLeft class="size-3.5" /> All Parasite work
			</a>
			<p class="mt-2 mono-label flex items-center gap-2 text-muted-foreground">
				<span class="h-px w-4 bg-primary" aria-hidden="true"></span>{project.name}{#if parasite} · Parasite{/if}
			</p>
			<div class="mt-1.5 flex flex-wrap items-center gap-2.5">
				<h1 class="max-w-3xl text-3xl font-extrabold leading-[1.05] tracking-[-0.035em]">{campaign.title}</h1>
				<StatusBadge status={campaign.status} />
				{#if campaign.mode}
					<Badge variant="secondary" class="bg-info/10 text-info">{MODE_LABELS[String(campaign.mode)] ?? String(campaign.mode)}</Badge>
				{/if}
			</div>
			{#if campaign.goal}
				<p class="mt-2.5 max-w-2xl text-sm leading-relaxed text-muted-foreground">{campaign.goal}</p>
			{/if}
		</div>
		<div class="flex flex-wrap items-center gap-2">
			<Button variant="ghost" size="sm" href={`/projects/${projectId}?tab=distribution`}>All Parasite work</Button>
			<Button variant="ghost" size="sm" onclick={() => void load(false)} disabled={busy !== ""}>
				<RefreshCw class={`size-3.5 ${busy === "reload" ? "animate-spin" : ""}`} /> Refresh
			</Button>
			{#if parasite}
				<div class="w-44">
					<SelectField
						value={activeMode}
						options={modes}
						onchange={changeMode}
						disabled={busy === "mode"}
					/>
				</div>
				<Button size="sm" onclick={() => run("plan", () => act(`/projects/${projectId}/parasite/${campaignId}/plan`, {}))} disabled={busy === "plan"}>
					<Play class="size-3.5" /> {busy === "plan" ? "Planning…" : "Plan next pieces"}
				</Button>
			{:else}
				<Button size="sm" onclick={() => run("find", () => act(`/projects/${projectId}/distribution/${campaignId}/find`, {}))} disabled={busy === "find"}>
					<Search class="size-3.5" /> {busy === "find" ? "Looking…" : "Find more opportunities"}
				</Button>
			{/if}
		</div>
	</header>

	<div class="flex flex-col gap-4">
		<!-- Scope / source -->
		<section class="surface overflow-hidden">
			<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h2 class="mono-label text-muted-foreground">{parasite ? "Scope" : "Source"}</h2>
				{#if sourcePublished || parasite}
					<Badge variant="secondary" class="bg-success/12 text-success">
						{campaign.scopeType === "website" ? "Whole website" : campaign.scopeType || "Scope"}
					</Badge>
				{:else}
					<Badge variant="secondary" class="bg-warning/15 text-warning">Not published yet — links stay unresolved</Badge>
				{/if}
			</div>
			<div class="flex flex-wrap items-start justify-between gap-3 p-5">
				<div class="min-w-0">
					{#if parasite}
						<p class="text-sm font-semibold">{campaign.scopeValue || "The whole website"}</p>
						{#if campaign.scopeUrl}
							<a class="mt-1 inline-flex break-all text-xs text-primary hover:underline" href={campaign.scopeUrl} target="_blank" rel="noopener">{campaign.scopeUrl}</a>
						{/if}
						<p class="mt-1 text-xs text-muted-foreground">
							{toInt(summary.pages ?? targetPages.length)} observed page(s) in scope · cadence every {toInt(campaign.cadenceDays, 2)} day(s)
						</p>
					{:else}
						<p class="text-sm font-semibold">{sourceArticle.title || sourceTopic.title || "Untitled source"}</p>
						{#if sourceTopic.keyword}
							<p class="mt-0.5 text-xs text-muted-foreground">Primary query: {sourceTopic.keyword}</p>
						{/if}
						{#if sourceArticle.id}
							<a class="mt-1 inline-flex text-xs text-primary hover:underline" href={`/projects/${projectId}/articles/${sourceArticle.id}`}>Open the article</a>
						{/if}
					{/if}
				</div>
				<div class="min-w-0 text-end">
					{#if sourceUrl}
						<a class="inline-flex h-8 items-center gap-1 text-xs font-medium text-muted-foreground hover:text-primary" href={sourceUrl} target="_blank" rel="noopener">
							View the live page <ExternalLink class="size-3.5" />
						</a>
					{/if}
					{#if Object.keys(summary).length}
						<p class="mt-1 text-xs text-muted-foreground">
							Last run: {toInt(summary.created)} new · {toInt(summary.skipped)} already known · source: {summary.source || summary.researchSource || "catalog"}
						</p>
					{/if}
				</div>
			</div>
			{#if parasite && targetPages.length}
				<details class="border-t border-border">
					<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3 text-xs text-muted-foreground">
						<ChevronDown class="size-3.5" /> Page priority ({targetPages.length})
					</summary>
					<ol class="flex list-decimal flex-col gap-1.5 px-5 pb-4 ps-8 text-xs">
						{#each targetPages.slice(0, 30) as page, i (page.url ?? i)}
							<li>
								<a class="break-all hover:text-primary" href={page.url} target="_blank" rel="noopener">{page.title || page.url}</a>
								<span class="text-muted-foreground"> · {page.kind} · {toInt(page.covered)} existing piece(s)</span>
							</li>
						{/each}
					</ol>
					<p class="px-5 pb-4 text-xs leading-relaxed text-muted-foreground">
						Order comes from page kind and existing coverage — commercial/evaluation pages first, then pages with no piece yet. No traffic or conversion data is connected, so priority never uses numbers it cannot observe.
					</p>
				</details>
			{/if}
		</section>

		{#if rec.message}
			<div class={`flex items-start gap-2 rounded-[10px] border px-4 py-3 text-sm ${["improve_first", "no_opportunity"].includes(String(rec.kind)) || rec.provisional ? "border-warning/30 bg-warning/5 text-warning" : "border-info/30 bg-info/5 text-info"}`}>
				<CircleAlert class="mt-0.5 size-4 flex-none" />
				<span class="leading-relaxed">{rec.message}</span>
			</div>
		{/if}

		<!-- Coverage -->
		{#if parasite}
			{@const underCovered = listOf<Record<string, any>>(coverage.underCovered)}
			{@const supported = listOf<Record<string, any>>(coverage.supported)}
			{@const unsuitable = listOf<Record<string, any>>(coverage.unsuitable)}
			<section class="surface overflow-hidden">
				<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Coverage</h2>
					<div class="flex flex-wrap items-center gap-1.5 text-xs">
						<Badge variant="secondary" class="bg-success/12 text-success">supported {toInt(totals.supported)}</Badge>
						<Badge variant="secondary" class="bg-info/10 text-info">upcoming {toInt(totals.upcoming)}</Badge>
						<Badge variant="secondary" class="bg-warning/15 text-warning">under-covered {toInt(totals.underCovered)}</Badge>
						<Badge variant="secondary">unsuitable {toInt(totals.unsuitable)}</Badge>
						<Button variant="ghost" size="xs" onclick={() => run("coverage", () => act(`/projects/${projectId}/parasite/${campaignId}/coverage`, {}))} disabled={busy === "coverage"}>
							Recompute
						</Button>
					</div>
				</div>
				<div class="grid grid-cols-1 divide-y divide-border sm:grid-cols-2 sm:divide-x sm:divide-y-0">
					<div class="p-5">
						<p class="mb-2 mono-label text-muted-foreground">Needs coverage</p>
						{#if underCovered.length}
							<ul class="flex flex-col gap-1.5 text-xs">
								{#each underCovered.slice(0, 12) as page, i (page.url ?? i)}
									<li class="flex items-center gap-2">
										<Badge variant="secondary" class="text-[0.65rem]">{page.kind}</Badge>
										<a class="min-w-0 flex-1 truncate hover:text-primary" href={page.url} target="_blank" rel="noopener">{page.title}</a>
									</li>
								{/each}
							</ul>
						{:else}
							<p class="text-xs text-muted-foreground">Every suitable page has at least one planned piece.</p>
						{/if}
					</div>
					<div class="p-5">
						<p class="mb-2 mono-label text-muted-foreground">Supported by published pieces</p>
						{#if supported.length}
							<ul class="flex flex-col gap-1.5 text-xs">
								{#each supported.slice(0, 12) as page, i (page.url ?? i)}
									<li class="flex items-center gap-2">
										<Badge variant="secondary" class="bg-success/12 text-success">{toInt(page.publishedPieces)}</Badge>
										<a class="min-w-0 flex-1 truncate hover:text-primary" href={page.url} target="_blank" rel="noopener">{page.title}</a>
									</li>
								{/each}
							</ul>
						{:else}
							<p class="text-xs text-muted-foreground">Nothing published yet. Publishing is not the same as ranking or conversions.</p>
						{/if}
					</div>
				</div>
				{#if unsuitable.length}
					<details class="border-t border-border">
						<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3 text-xs text-muted-foreground">
							<ChevronDown class="size-3.5" /> Not suitable for links ({unsuitable.length})
						</summary>
						<ul class="flex flex-col gap-1.5 px-5 pb-4 text-xs">
							{#each unsuitable.slice(0, 30) as page, i (page.url ?? i)}
								<li>
									<a class="break-all hover:text-primary" href={page.url} target="_blank" rel="noopener">{page.title}</a>
									<span class="mt-0.5 block text-muted-foreground">{page.reason}</span>
								</li>
							{/each}
						</ul>
					</details>
				{/if}
			</section>
		{/if}

		{#if !parasite && !sourcePublished}
			<div class="flex items-start gap-2 rounded-[10px] border border-warning/30 bg-warning/5 px-4 py-3 text-sm text-warning">
				<CircleAlert class="mt-0.5 size-4 flex-none" />
				<span class="leading-relaxed">This source has no live URL. Contributions are prepared with a link placeholder and stay marked <b>waiting for the source page</b> until it is published.</span>
			</div>
		{/if}

		<!-- Pieces -->
		<section class="surface overflow-hidden">
			<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h2 class="mono-label text-muted-foreground">Pieces</h2>
				<div class="flex flex-wrap items-center gap-1.5 text-xs">
					{#each Object.entries(counts) as [key, value] (key)}
						{#if toInt(value)}
							<Badge variant="secondary">{COUNT_LABELS[key] ?? key} {toInt(value)}</Badge>
						{/if}
					{/each}
				</div>
			</div>
			{#if opportunities.length}
				<ul class="divide-y divide-border">
					{#each opportunities as o (o.id)}
						{@const links = linksByPiece[String(o.id)] ?? []}
						<li class="px-5 py-4">
							<div class="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
								<div class="min-w-0 flex-1">
									<div class="flex flex-wrap items-center gap-2">
										<a class="text-sm font-semibold hover:text-primary" href={`/projects/${projectId}/distribution/${campaignId}/opportunities/${o.id}`}>
											{o.draftHeadline || o.headline || o.destinationName || o.platform}
										</a>
										<StatusBadge status={o.status} />
										{#if o.publishState && o.publishState !== "idle"}
											<Badge variant="secondary" class="bg-info/10 text-info">{o.publishState}</Badge>
										{/if}
										{#if o.provisional}
											<Badge variant="secondary" class="bg-warning/15 text-warning" title="No account or live research confirms this">Provisional</Badge>
										{/if}
									</div>
									<p class="mt-1 text-xs text-muted-foreground">
										{o.platform}{#if o.platformAccount} · {o.platformAccount}{/if}{#if o.format} · {o.format}{/if}
									</p>
									{#if o.pageTitle}
										<p class="mt-1 text-xs text-muted-foreground">Promotes: {o.pageTitle}</p>
									{/if}
									{#if links.filter((l) => l.include).length}
										<p class="mt-1 text-xs text-muted-foreground">
											Links: {links.filter((l) => l.include).map((l) => l.anchor || l.url).join(" · ")}
										</p>
									{/if}
									{#if o.whyFit}
										<p class="mt-1.5 max-w-3xl text-xs leading-relaxed text-muted-foreground">{o.whyFit}</p>
									{/if}
									{#if o.lastError}
										<p class="mt-1 max-w-3xl text-xs leading-relaxed text-destructive">{o.lastError}</p>
									{/if}
								</div>
								<div class="flex flex-col items-end gap-1.5">
									{#if o.scheduledAt}
										<span class="text-xs text-muted-foreground">{locDt(o.scheduledAt)}</span>
									{/if}
									{#if o.dependency && o.dependency !== "none"}
										<Badge variant="secondary" class="bg-warning/15 text-warning">{o.dependency}</Badge>
									{/if}
									{#if o.publishedUrl}
										<a class="text-xs text-primary hover:underline" href={o.publishedUrl} target="_blank" rel="noopener">Published piece</a>
									{/if}
									{#if o.publicationId}
										<span class="font-mono text-[0.7rem] text-muted-foreground">id {o.publicationId}</span>
									{/if}
									<Button variant="ghost" size="xs" onclick={() => openPiece(o)}>
										{o.draftBody ? "Open" : "Prepare"}
									</Button>
								</div>
							</div>
						</li>
					{/each}
				</ul>
			{:else}
				<div class="p-4">
					<Empty compact title="No pieces yet" hint="Plan the next pieces. Parasite chooses pages that are not yet covered." />
				</div>
			{/if}
		</section>
	</div>
{/if}
