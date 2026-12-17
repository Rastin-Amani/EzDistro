<script lang="ts">
	import { onDestroy } from "svelte";
	import { ArrowLeft, MoreHorizontal, RefreshCw, ChevronDown } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Switch } from "$lib/components/ui/switch";
	import * as DropdownMenu from "$lib/components/ui/dropdown-menu";
	import { getPage, runAction, isErrorEnvelope, eventMessage } from "$lib/api";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { router, navigate } from "$lib/router.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { toast } from "svelte-sonner";
	import Lazy from "$lib/components/app/Lazy.svelte";

	const TAB_LOADERS: Record<string, () => Promise<any>> = {
		overview: () => import("$lib/pages/tabs/OverviewTab.svelte"),
		research: () => import("$lib/pages/tabs/ResearchTab.svelte"),
		opportunities: () => import("$lib/pages/tabs/OpportunitiesTab.svelte"),
		topics: () => import("$lib/pages/tabs/TopicsTab.svelte"),
		articles: () => import("$lib/pages/tabs/ArticlesTab.svelte"),
		links: () => import("$lib/pages/tabs/LinksTab.svelte"),
		distribution: () => import("$lib/pages/tabs/DistributionTab.svelte"),
		publishing: () => import("$lib/pages/tabs/PublishingTab.svelte"),
		index_now: () => import("$lib/pages/tabs/IndexNowTab.svelte"),
		settings: () => import("$lib/pages/tabs/SettingsTab.svelte"),
		advanced: () => import("$lib/pages/tabs/AdvancedTab.svelte"),
		integrations: () => import("$lib/pages/tabs/IntegrationsTab.svelte"),
		ai_models: () => import("$lib/pages/tabs/AiModelsTab.svelte"),
		prompts: () => import("$lib/pages/tabs/PromptsTab.svelte"),
		retrieval: () => import("$lib/pages/tabs/RetrievalTab.svelte"),
		images: () => import("$lib/pages/tabs/ImagesTab.svelte"),
		indexing: () => import("$lib/pages/tabs/IndexingTab.svelte"),
		jobs: () => import("$lib/pages/tabs/JobsTab.svelte"),
		logs: () => import("$lib/pages/tabs/LogsTab.svelte"),
	};

	let { projectId, tab }: { projectId: string; tab: string } = $props();

	const TABS: { key: string; label: string; group: string }[] = [
		{ key: "overview", label: "Overview", group: "grow" },
		{ key: "research", label: "Find opportunities", group: "grow" },
		{ key: "opportunities", label: "Opportunities", group: "grow" },
		{ key: "topics", label: "Content plan", group: "grow" },
		{ key: "articles", label: "Articles", group: "grow" },
		{ key: "links", label: "Internal links", group: "grow" },
		{ key: "distribution", label: "Parasite", group: "grow" },
		{ key: "publishing", label: "Published", group: "grow" },
		{ key: "index_now", label: "Index Now", group: "grow" },
		{ key: "settings", label: "Website setup", group: "setup" },
		{ key: "advanced", label: "Advanced", group: "setup" },
	];
	const HIDDEN = ["integrations", "images", "ai_models", "prompts", "retrieval", "indexing", "jobs", "logs"];

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let busy = $state(false);
	let seq = 0;
	let stripEl: HTMLElement | undefined = $state();

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage(`/projects/${projectId}?tab=${encodeURIComponent(tab)}${extraQuery()}`);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
				queueMicrotask(revealTab);
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load this website.";
			} else if (env.kind === "not_found") {
				loadError = "Website not found or access denied.";
			}
		} finally {
			if (showSpinner) stopLoading();
		}
	}

	function extraQuery(): string {
		const params = new URLSearchParams(router.search);
		let out = "";
		for (const key of ["status", "q", "ptype", "ga"]) {
			const val = params.get(key);
			if (val) out += `&${key}=${encodeURIComponent(val)}`;
		}
		return out;
	}

	function revealTab() {
		const visible = HIDDEN.includes(tab) ? "advanced" : tab;
		const el = stripEl?.querySelector(`[data-tab="${visible}"]`);
		el?.scrollIntoView({ block: "nearest", inline: "center" });
	}

	$effect(() => {
		void router.url;
		void load();
	});

	const off = onRefresh(() => void load(false));
	onDestroy(off);

	let project = $derived<Record<string, any>>(ctx?.project ?? { id: projectId, name: "", slug: "", status: "active" });
	let tabs = $derived((ctx?.tabs as string[] | undefined) ?? TABS.map((t) => t.key));
	let activeVisible = $derived(HIDDEN.includes(tab) ? "advanced" : tab);
	let allTabs = $derived(TABS);
	let tabProps: Record<string, any> = $derived({ ctx, projectId });

	async function toggleStatus(checked: boolean) {
		busy = true;
		const env = await runAction(`/projects/${projectId}/toggle-status`, {});
		busy = false;
		if (ctx && env.kind === "events") {
			ctx = { ...ctx, project: { ...project, status: checked ? "active" : "inactive" } };
		}
	}

	async function runIndex() {
		busy = true;
		const env = await runAction(`/projects/${projectId}/run-index`, {});
		busy = false;
		if (env.kind === "error") toast.error(env.message || "Could not refresh site content");
	}

	async function deleteProject() {
		const ok = await confirmDialog({
			title: "Delete project?",
			description: `Project “${project.name}” and all related data will be deleted. This cannot be undone.`,
			confirmLabel: "Delete project",
			destructive: true,
		});
		if (!ok) return;
		busy = true;
		const env = await runAction(`/projects/${projectId}/delete`, {});
		busy = false;
		if (env.kind === "error") toast.error(env.message || "Could not delete project");
	}
</script>

{#if loadError && !ctx}
	<div class="surface border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-5" aria-busy="true">
		<div class="h-24 rounded-[18px] border border-border bg-card"></div>
		<div class="h-11 rounded-full border border-border bg-card"></div>
		<div class="h-80 rounded-[18px] border border-border bg-card"></div>
	</div>
{:else}
	{#if loadError}
		<div class="mb-4 rounded-[11px] border border-warning/30 bg-warning/5 px-3.5 py-2.5 text-sm text-warning">
			{loadError}
		</div>
	{/if}

	<header class="mb-5 motion-safe:animate-rise">
		<a
			href="/projects"
			class="group mb-4 inline-flex items-center gap-1.5 rounded-lg text-xs font-medium text-muted-foreground transition-colors hover:text-foreground"
		>
			<ArrowLeft class="size-3.5 transition-transform duration-150 group-hover:-translate-x-0.5" aria-hidden="true" />
			All websites
		</a>

		<div class="flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
			<div class="flex min-w-0 items-start gap-3.5">
				<span
					class="relative grid size-12 flex-none place-items-center overflow-hidden rounded-[15px] bg-foreground text-lg font-extrabold uppercase text-background shadow-[inset_0_1px_0_rgb(255_255_255/0.18),0_10px_24px_-12px_rgb(0_0_0/0.45)]"
					aria-hidden="true"
				>
					<span class="absolute inset-0 bg-[radial-gradient(90%_90%_at_20%_0%,color-mix(in_oklab,var(--primary)_55%,transparent),transparent_70%)] opacity-60"></span>
					<span class="relative">{String(project.name || "?").slice(0, 1)}</span>
				</span>
				<div class="min-w-0">
					<div class="flex flex-wrap items-center gap-x-2.5 gap-y-1">
						<h1 class="truncate text-2xl font-extrabold leading-tight tracking-[-0.035em] sm:text-[1.85rem]">{project.name}</h1>
						<span
							class={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[0.68rem] font-semibold ${
								project.status === "inactive"
									? "border-border bg-muted text-muted-foreground"
									: "border-success/15 bg-success/10 text-success"
							}`}
						>
							<span class={`size-1.5 rounded-full ${project.status === "inactive" ? "bg-muted-foreground/60" : "bg-success"}`} aria-hidden="true"></span>
							{project.status === "inactive" ? "Paused" : "Active"}
						</span>
					</div>
					<p class="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs text-muted-foreground">
						<span class="truncate font-mono text-[0.7rem] tracking-[0.02em]" dir="ltr">{project.slug}</span>
						<span aria-hidden="true">·</span>
						<span>Website workspace</span>
					</p>
				</div>
			</div>

			<div class="flex flex-wrap items-center gap-1.5">
				<label
					class="flex h-9 items-center gap-2 rounded-[11px] border border-border bg-card px-2.5 text-xs font-medium text-muted-foreground shadow-[0_1px_2px_rgb(0_0_0/0.03)]"
				>
					<Switch checked={project.status !== "inactive"} disabled={busy} onCheckedChange={toggleStatus} size="sm" aria-label="Website active" />
					<span>{project.status === "inactive" ? "Paused" : "Active"}</span>
				</label>
				<Button href={`/projects/${projectId}?tab=topics`} size="sm" class="h-9">
					Continue writing
				</Button>
				<Button variant="outline" size="sm" class="h-9" onclick={runIndex} disabled={busy}>
					<RefreshCw class={`size-3.5 ${busy ? "animate-spin" : ""}`} />
					<span class="hidden sm:inline">Refresh site content</span>
					<span class="sr-only sm:hidden">Refresh site content</span>
				</Button>
				<DropdownMenu.Root>
					<DropdownMenu.Trigger>
						{#snippet child({ props })}
							<button
								{...props}
								type="button"
								class="grid size-9 place-items-center rounded-[11px] border border-transparent text-muted-foreground transition-colors hover:border-border hover:bg-muted hover:text-foreground"
								aria-label="More actions"
							>
								<MoreHorizontal class="size-4" />
							</button>
						{/snippet}
					</DropdownMenu.Trigger>
					<DropdownMenu.Content align="end" class="w-48">
						<DropdownMenu.Item onSelect={deleteProject} class="text-destructive focus:text-destructive">
							Delete project
						</DropdownMenu.Item>
					</DropdownMenu.Content>
				</DropdownMenu.Root>
			</div>
		</div>
	</header>

	<div class="flex flex-col gap-6">
		<nav
			bind:this={stripEl}
			class="sticky top-[calc(3.75rem_+_env(safe-area-inset-top))] z-20 -mx-4 border-y border-border bg-background/88 px-4 py-2 backdrop-blur-xl sm:-mx-7 sm:px-7 md:top-0 md:-mx-9 md:px-9 lg:-mx-12 lg:px-12"
			aria-label="Website sections"
		>
			<div class="flex flex-nowrap items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden lg:flex-wrap lg:gap-y-1.5 lg:overflow-visible">
				{#each allTabs as t, i (t.key)}
					{#if i > 0 && allTabs[i - 1].group !== t.group}
						<span class="mx-1.5 h-4 w-px flex-none bg-border lg:hidden" aria-hidden="true"></span>
						<span class="hidden lg:block lg:basis-full" aria-hidden="true"></span>
					{/if}
					<a
						href={`/projects/${projectId}?tab=${t.key}`}
						data-tab={t.key}
						aria-current={activeVisible === t.key ? "page" : undefined}
						class="whitespace-nowrap rounded-full border border-transparent px-3 py-1.5 text-[0.8125rem] font-medium text-muted-foreground transition-[color,background-color,border-color,box-shadow] duration-150 hover:bg-muted hover:text-foreground aria-[current=page]:border-primary aria-[current=page]:bg-primary aria-[current=page]:font-semibold aria-[current=page]:text-primary-foreground aria-[current=page]:shadow-[0_4px_12px_-6px_color-mix(in_oklab,var(--primary)_80%,transparent)]"
					>
						{t.label}
					</a>
				{/each}
			</div>
		</nav>

		<div class="min-w-0 motion-safe:animate-fade">
			{#key tab}
				<Lazy loader={TAB_LOADERS[tab] ?? TAB_LOADERS.overview} props={tabProps} />
			{/key}
		</div>
	</div>
{/if}
