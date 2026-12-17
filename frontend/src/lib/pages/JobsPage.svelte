<script lang="ts">
	import { onDestroy } from "svelte";
	import { Check, TriangleAlert, LoaderCircle, Clock, ChevronLeft, ChevronRight } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Progress } from "$lib/components/ui/progress";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPage } from "$lib/api";
	import { router, navigate } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, toInt, locDt } from "$lib/format";

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage("/jobs" + router.search);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load activity.";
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

	const LABELS: Record<string, string> = {
		index_project: "Refresh website content",
		write_article: "Write an article",
		publish_article: "Publish an article",
		research_run: "Find content opportunities",
		wordpress_sync: "Read WordPress pages",
		analyze_landing_page: "Learn about your business",
		generate_images: "Create article images",
	};
	const STATES: Record<string, string> = {
		pending: "Waiting to start",
		running: "In progress",
		retrying: "Trying again automatically",
		failed: "Needs attention",
		completed: "Finished",
		cancelled: "Stopped",
	};

	let jobs = $derived(listOf<Record<string, any>>(ctx?.jobs));
	let total = $derived(toInt(ctx?.total));
	let page = $derived(toInt(ctx?.page, 1));
	let pages = $derived(toInt(ctx?.pages, 1));
	let projects = $derived(listOf<Record<string, any>>(ctx?.projects));
	let filters = $derived<Record<string, string>>(ctx?.filters ?? {});
	let statuses = $derived(listOf<string>(ctx?.statuses));

	let projectFilter = $state("");
	let statusFilter = $state("");
	$effect(() => {
		projectFilter = String(filters.project ?? "");
		statusFilter = String(filters.status ?? "");
	});

	let projectOptions = $derived([
		{ value: "", label: "All websites" },
		...projects.map((p) => ({ value: String(p.id), label: String(p.name || p.id) })),
	]);
	let statusOptions = $derived([
		{ value: "", label: "All activity" },
		...statuses.map((s) => ({ value: s, label: STATES[s] ?? s })),
	]);
	let hasFilters = $derived(Boolean(filters.project || filters.status));

	function applyFilters() {
		const params = new URLSearchParams();
		if (projectFilter) params.set("project", projectFilter);
		if (statusFilter) params.set("status", statusFilter);
		const qs = params.toString();
		navigate(`/jobs${qs ? `?${qs}` : ""}`);
	}

	function pageHref(target: number) {
		const params = new URLSearchParams();
		params.set("page", String(target));
		if (filters.project) params.set("project", filters.project);
		if (filters.status) params.set("status", filters.status);
		return `/jobs?${params.toString()}`;
	}

	function siteName(job: Record<string, any>) {
		const site = projects.find((p) => p.id === job.project);
		return site ? String(site.name) : "Website";
	}

	async function retryJob(job: Record<string, any>) {
		await act(`/jobs/${job.id}/retry`, {});
	}

	async function cancelJob(job: Record<string, any>) {
		const ok = await confirmDialog({
			title: "Stop this task?",
			description: "The job stops at the first opportunity.",
			confirmLabel: "Stop task",
			destructive: true,
		});
		if (!ok) return;
		await act(`/jobs/${job.id}/cancel`, {});
	}
</script>

<PageHeader title="Activity" subtitle="Follow the work and pick up anything that needs another try." eyebrow="Work history">
	<Button variant="ghost" size="sm" href="/schedules">View automation</Button>
</PageHeader>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-3" aria-busy="true">
		<div class="h-20 rounded-xl border border-border bg-card"></div>
		{#each [1, 2, 3, 4] as i (i)}
			<div class="h-20 rounded-xl border border-border bg-card"></div>
		{/each}
	</div>
{:else}
	<form
		onsubmit={(e) => {
			e.preventDefault();
			applyFilters();
		}}
		class="mb-6 rounded-xl border border-border bg-muted/40 p-5"
	>
		<div class="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end">
			<div class="flex w-full min-w-0 flex-col gap-1.5 sm:w-56">
				<span class="text-xs font-medium text-muted-foreground">Website</span>
				<SelectField bind:value={projectFilter} options={projectOptions} placeholder="All websites" />
			</div>
			<div class="flex w-full min-w-0 flex-col gap-1.5 sm:w-56">
				<span class="text-xs font-medium text-muted-foreground">Status</span>
				<SelectField bind:value={statusFilter} options={statusOptions} placeholder="All activity" />
			</div>
			<div class="flex items-center gap-2">
				<Button type="submit">Show activity</Button>
				{#if hasFilters}
					<Button variant="ghost" href="/jobs">Clear filters</Button>
				{/if}
			</div>
		</div>
	</form>

	<div class="mb-1 flex flex-wrap items-baseline justify-between gap-2 border-b border-border pb-3">
		<h2 class="mono-label text-muted-foreground">Latest work</h2>
		<p class="text-xs tabular-nums text-muted-foreground">{total} results · newest first</p>
	</div>

	{#if jobs.length}
		<ul class="divide-y divide-border">
			{#each jobs as job (job.id)}
				<li class="flex flex-wrap items-center gap-x-4 gap-y-3 py-4">
					<span
						class="grid size-8 flex-none place-items-center rounded-full {job.status === 'completed'
							? 'bg-success/10 text-success'
							: job.status === 'failed'
								? 'bg-destructive/10 text-destructive'
								: job.status === 'running' || job.status === 'retrying'
									? 'bg-primary/10 text-primary'
									: 'bg-muted text-muted-foreground'}"
						aria-hidden="true"
					>
						{#if job.status === "completed"}
							<Check class="size-3.5" strokeWidth={2.4} />
						{:else if job.status === "failed"}
							<TriangleAlert class="size-3.5" strokeWidth={2.4} />
						{:else if job.status === "running" || job.status === "retrying"}
							<LoaderCircle class="size-3.5 animate-spin" strokeWidth={2.4} />
						{:else}
							<Clock class="size-3.5" strokeWidth={2} />
						{/if}
					</span>
					<div class="min-w-0 flex-1">
						<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
							<h2 class="text-sm font-semibold">
								{LABELS[String(job.type)] ?? String(job.type || "").replaceAll("_", " ")}
							</h2>
							<StatusBadge
								status={job.status}
								label={STATES[String(job.status)] ?? String(job.status)}
								tone={job.status === "pending" ? "neutral" : undefined}
								class="h-5 px-2 text-[0.6875rem]"
							/>
						</div>
						<p class="mt-0.5 truncate text-xs text-muted-foreground">
							{siteName(job)} · {locDt(job.created)}
						</p>
						{#if job.status === "failed"}
							<p class="mt-1.5 text-xs leading-relaxed text-destructive/90">
								This task could not finish. Try again or check the website’s connections.
							</p>
						{/if}
					</div>
					<div class="flex w-full flex-wrap items-center justify-end gap-2 sm:w-auto">
						{#if job.status === "running"}
							<Progress value={toInt(job.progress)} max={100} class="h-1.5 w-28" />
							<span class="text-xs tabular-nums text-muted-foreground">{toInt(job.progress)}%</span>
						{/if}
						{#if job.status === "failed"}
							<Button size="sm" onclick={() => void retryJob(job)}>Try again</Button>
						{/if}
						{#if ["pending", "running", "retrying"].includes(String(job.status))}
							<Button variant="ghost" size="sm" onclick={() => void cancelJob(job)}>Stop task</Button>
						{/if}
						<Button variant="ghost" size="sm" href={`/jobs/${job.id}`}>Details</Button>
						<Button variant="ghost" size="sm" href={`/projects/${job.project}`} class="text-muted-foreground">
							Open website
						</Button>
					</div>
				</li>
			{/each}
		</ul>

		{#if pages > 1}
			<nav class="mt-4 flex justify-end" aria-label="Activity pages">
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
		<div class="py-4">
			<Empty title="No activity yet" hint="Work will appear here when you research, write, or publish content." />
		</div>
	{/if}
{/if}
