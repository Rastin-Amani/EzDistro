<script lang="ts">
	import { onDestroy } from "svelte";
	import { ChevronLeft, ChevronRight } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPage } from "$lib/api";
	import { router, navigate } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { listOf, toInt, locDt } from "$lib/format";

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage("/failed" + router.search);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load failed jobs.";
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

	let jobs = $derived(listOf<Record<string, any>>(ctx?.jobs));
	let total = $derived(toInt(ctx?.total));
	let page = $derived(toInt(ctx?.page, 1));
	let pages = $derived(toInt(ctx?.pages, 1));
	let projects = $derived(listOf<Record<string, any>>(ctx?.projects));
	let reasons = $derived(listOf<string>(ctx?.reasons));
	let jobTypes = $derived(listOf<string>(ctx?.job_types));
	let filters = $derived<Record<string, string>>(ctx?.filters ?? {});

	let projectFilter = $state("");
	let stageFilter = $state("");
	let reasonFilter = $state("");
	$effect(() => {
		projectFilter = String(filters.project ?? "");
		stageFilter = String(filters.stage ?? "");
		reasonFilter = String(filters.reason ?? "");
	});

	let projectOptions = $derived([
		{ value: "", label: "All projects" },
		...projects.map((p) => ({ value: String(p.id), label: String(p.name || p.id) })),
	]);
	let stageOptions = $derived([
		{ value: "", label: "All stages" },
		...jobTypes.map((t) => ({ value: t, label: t })),
	]);
	let reasonOptions = $derived([
		{ value: "", label: "All reasons" },
		...reasons.map((code) => ({ value: code, label: code })),
	]);
	let hasFilters = $derived(Boolean(filters.project || filters.stage || filters.reason));

	function applyFilters() {
		const params = new URLSearchParams();
		if (projectFilter) params.set("project", projectFilter);
		if (stageFilter) params.set("stage", stageFilter);
		if (reasonFilter) params.set("reason", reasonFilter);
		const qs = params.toString();
		navigate(`/failed${qs ? `?${qs}` : ""}`);
	}

	function pageHref(target: number) {
		const params = new URLSearchParams();
		params.set("page", String(target));
		if (filters.project) params.set("project", filters.project);
		if (filters.stage) params.set("stage", filters.stage);
		if (filters.reason) params.set("reason", filters.reason);
		return `/failed?${params.toString()}`;
	}

	async function retryJob(id: string) {
		await act(`/jobs/${id}/retry`, {});
	}
</script>

<PageHeader title="Failed jobs" subtitle="Jobs that hit errors and need attention" eyebrow="Monitoring">
	<Button variant="ghost" size="sm" href="/jobs">All jobs</Button>
</PageHeader>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-4" aria-busy="true">
		<div class="h-24 rounded-xl border border-border bg-card"></div>
		{#each [1, 2, 3] as i (i)}
			<div class="h-28 rounded-xl border border-border bg-card"></div>
		{/each}
	</div>
{:else}
	<div class="flex flex-col gap-5">
		<form
			onsubmit={(e) => {
				e.preventDefault();
				applyFilters();
			}}
			class="rounded-xl border border-border bg-muted/40 p-5"
		>
			<div class="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end">
				<div class="flex w-full min-w-0 flex-col gap-1.5 sm:w-52">
					<span class="text-xs font-medium text-muted-foreground">Project</span>
					<SelectField bind:value={projectFilter} options={projectOptions} placeholder="All projects" />
				</div>
				<div class="flex w-full min-w-0 flex-col gap-1.5 sm:w-52">
					<span class="text-xs font-medium text-muted-foreground">Stage</span>
					<SelectField bind:value={stageFilter} options={stageOptions} placeholder="All stages" />
				</div>
				<div class="flex w-full min-w-0 flex-col gap-1.5 sm:w-44">
					<span class="text-xs font-medium text-muted-foreground">Reason</span>
					<SelectField bind:value={reasonFilter} options={reasonOptions} placeholder="All reasons" />
				</div>
				<div class="flex items-center gap-2">
					<Button type="submit">Apply filter</Button>
					<Button variant="ghost" href="/failed">Clear</Button>
				</div>
			</div>
		</form>

		<div class="flex flex-wrap items-baseline justify-between gap-2 border-b border-border pb-3">
			<h2 class="mono-label text-muted-foreground">Needs attention</h2>
			<p class="text-xs tabular-nums text-muted-foreground">{total} failed</p>
		</div>

		{#if jobs.length}
			<ul class="flex flex-col gap-2.5" id="failed-list">
				{#each jobs as job (job.id)}
					<li class="rounded-xl border border-destructive/25 bg-card p-5">
						<div class="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
							<div class="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1">
								<Badge variant="secondary" class="bg-destructive/10 text-destructive">{job.type}</Badge>
								<span class="font-mono text-[0.7rem] text-muted-foreground" dir="ltr">{String(job.project || "").slice(0, 8)}</span>
								<span class="text-[0.7rem] tabular-nums text-muted-foreground">{locDt(job.updated)}</span>
							</div>
							<Button size="sm" class="shrink-0" onclick={() => void retryJob(String(job.id))}>Retry</Button>
						</div>
						{#if job.errorCode}
							<div class="mt-2.5 rounded-[10px] border border-destructive/20 bg-destructive/5 px-3 py-2 font-mono text-xs leading-relaxed" dir="ltr">
								<span class="font-semibold text-destructive">{job.errorCode}:</span>
								<span class="line-clamp-2 align-top text-muted-foreground" title={String(job.errorMessage || "")}>{job.errorMessage}</span>
								{#if job.errorDetails?.attempts}
									<span class="text-muted-foreground">(attempt {job.errorDetails.attempts})</span>
								{/if}
							</div>
						{/if}
						<div class="mt-2.5 flex justify-end">
							<Button variant="ghost" size="xs" href={`/jobs/${job.id}`}>Open job</Button>
						</div>
					</li>
				{/each}
			</ul>

			{#if pages > 1}
				<nav class="flex justify-end" aria-label="Failed job pages">
					<div class="flex items-center gap-1">
						{#if page > 1}
							<Button variant="outline" size="sm" href={pageHref(page - 1)}>
								<ChevronLeft class="size-3.5" />
								Previous
							</Button>
						{/if}
						<span class="px-2 text-xs tabular-nums text-muted-foreground">{page} / {pages}</span>
						{#if page < pages}
							<Button variant="outline" size="sm" href={pageHref(page + 1)}>
								Next
								<ChevronRight class="size-3.5" />
							</Button>
						{/if}
					</div>
				</nav>
			{/if}
		{:else}
			<section class="rounded-xl border border-border bg-card">
				<div class="p-4">
					{#if hasFilters}
						<Empty title="No failed jobs match these filters" hint="Try clearing a filter." />
					{:else}
						<Empty title="No failed jobs" hint="Everything is running as planned." />
					{/if}
				</div>
			</section>
		{/if}
	</div>
{/if}
