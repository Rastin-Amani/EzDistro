<script lang="ts">
	import { onDestroy } from "svelte";
	import { Plus, Upload, Search, MoreHorizontal, ArrowLeft, CheckCircle2 } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Label } from "$lib/components/ui/label";
	import { Textarea } from "$lib/components/ui/textarea";
	import { Checkbox } from "$lib/components/ui/checkbox";
	import { Badge } from "$lib/components/ui/badge";
	import * as DropdownMenu from "$lib/components/ui/dropdown-menu";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Modal from "$lib/components/app/Modal.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import { act, getPage, runAction, isErrorEnvelope } from "$lib/api";
	import { router, navigate } from "$lib/router.svelte";
	import { onRefresh, setShellContext, emitRefresh, startLoading, stopLoading } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, locInt, toInt, statusLabel } from "$lib/format";
	import { toast } from "svelte-sonner";

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage("/projects/" + encodeURIComponent(projectId) + "/topics" + router.search);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load topics.";
			} else if (env.kind === "not_found") {
				loadError = "Website not found or access denied.";
			}
		} finally {
			if (showSpinner) stopLoading();
		}
	}

	let { projectId }: { projectId: string } = $props();

	$effect(() => {
		void router.url;
		void load();
	});
	const off = onRefresh(() => void load(false));
	onDestroy(off);

	let project = $derived<Record<string, any>>(ctx?.project ?? { id: projectId, name: "" });
	let topics = $derived(listOf<Record<string, any>>(ctx?.topics));
	let total = $derived(toInt(ctx?.total));
	let page = $derived(toInt(ctx?.page, 1));
	let pages = $derived(toInt(ctx?.pages, 1));
	let statusFilter = $derived(String(ctx?.status_filter || ""));
	let q = $derived(String(ctx?.q || ""));
	let sort = $derived(String(ctx?.sort || "priority"));
	let counts = $derived<Record<string, number>>(ctx?.counts ?? {});
	let statuses = $derived(listOf<string>(ctx?.statuses));
	let allCount = $derived(Object.values(counts).reduce((a, b) => a + toInt(b), 0));

	let search = $state("");
	$effect(() => {
		search = q;
	});

	const SORTS = [
		{ key: "priority", label: "Priority" },
		{ key: "priority_asc", label: "Priority ↑" },
		{ key: "created", label: "Newest" },
		{ key: "title", label: "Title" },
	];
	const STATUS_OPTIONS = [
		{ value: "", label: "All statuses" },
		...["planned", "queued", "planning", "outline_ready", "writing", "review", "publishing", "published", "failed", "cancelled"].map((s) => ({
			value: s,
			label: statusLabel(s),
		})),
	];
	const TYPE_OPTIONS = [
		{ value: "article", label: "Article" },
		{ value: "pillar_page", label: "Pillar page" },
		{ value: "guide", label: "Guide" },
		{ value: "news", label: "News" },
	];

	function go(patch: Record<string, string | number | undefined>) {
		const params = new URLSearchParams();
		const base: Record<string, any> = { status: statusFilter, q, sort, page: 1, ...patch };
		for (const [k, v] of Object.entries(base)) {
			if (v === "" || v === undefined || v === null) continue;
			if (k === "page" && Number(v) <= 1) continue;
			if (k === "sort" && v === "priority") continue;
			params.set(k, String(v));
		}
		const qs = params.toString();
		navigate(`/projects/${projectId}/topics${qs ? `?${qs}` : ""}`);
	}

	// Selection / bulk
	let selected = $state<Set<string>>(new Set());
	$effect(() => {
		// clear selection when page/context changes
		void topics;
		selected = new Set();
	});
	let allSelected = $derived(topics.length > 0 && topics.every((t) => selected.has(String(t.id))));
	function toggle(id: string) {
		const next = new Set(selected);
		if (next.has(id)) next.delete(id);
		else next.add(id);
		selected = next;
	}
	function toggleAll() {
		selected = allSelected ? new Set() : new Set(topics.map((t) => String(t.id)));
	}
	async function bulk(action: string) {
		if (!selected.size) return;
		if (action === "cancel") {
			const ok = await confirmDialog({ title: `Cancel ${selected.size} topics?`, confirmLabel: "Cancel topics", destructive: true });
			if (!ok) return;
		}
		const env = await act(`/projects/${projectId}/topics/bulk`, { action, topic_ids: Array.from(selected).join(",") });
		if (!isErrorEnvelope(env)) selected = new Set();
	}

	// Row actions
	async function writeTopic(t: Record<string, any>) {
		await act(`/projects/${projectId}/topics/${t.id}/write`, {});
	}
	async function cancelTopic(t: Record<string, any>) {
		await act(`/projects/${projectId}/topics/${t.id}/cancel`, {});
	}
	async function deleteTopic(t: Record<string, any>) {
		const ok = await confirmDialog({ title: "Delete this topic?", description: `“${t.title}” will be removed. This cannot be undone.`, confirmLabel: "Delete", destructive: true });
		if (!ok) return;
		await act(`/projects/${projectId}/topics/${t.id}/delete`, {});
	}
	async function distributeTopic(t: Record<string, any>) {
		const env = await act(`/projects/${projectId}/distribution/start`, { source_type: "topic", topic_id: t.id });
		if (!isErrorEnvelope(env)) toast.success("Distribution campaign started");
	}

	// Add modal
	let addOpen = $state(false);
	let addBusy = $state(false);
	let addError = $state("");
	let addForm = $state({ title: "", keyword: "", type: "article", pillar: "", cluster: "", priority: "0", week: "", url: "" });
	function openAdd() {
		addForm = { title: "", keyword: "", type: "article", pillar: "", cluster: "", priority: "0", week: "", url: "" };
		addError = "";
		addOpen = true;
	}
	async function submitAdd(e: SubmitEvent) {
		e.preventDefault();
		if (addBusy) return;
		if (!addForm.title.trim()) {
			addError = "Enter a topic title.";
			return;
		}
		addBusy = true;
		const env = await runAction(`/projects/${projectId}/topics`, { ...addForm });
		addBusy = false;
		if (isErrorEnvelope(env)) {
			addError = env.kind === "error" ? env.message || "Could not add topic." : "Could not add topic.";
			return;
		}
		addOpen = false;
		emitRefresh("refresh");
	}

	// Import modal
	let importOpen = $state(false);
	let importStep = $state<1 | 2 | 3>(1);
	let importBusy = $state(false);
	let importFile = $state<File | null>(null);
	let importText = $state("");
	let mappingCtx = $state<Record<string, any> | null>(null);
	let mapping = $state<Record<string, string>>({});
	let resultSummary = $state<Record<string, any> | null>(null);
	let resultName = $state("");
	function openImport() {
		importStep = 1;
		importText = "";
		importFile = null;
		mappingCtx = null;
		mapping = {};
		resultSummary = null;
		importOpen = true;
	}
	async function previewImport(e: SubmitEvent) {
		e.preventDefault();
		if (importBusy) return;
		if (!importText.trim() && !importFile) {
			toast.error("Paste some text or choose a CSV file.");
			return;
		}
		importBusy = true;
		const fd = new FormData();
		fd.append("csv_text", importText);
		if (importFile) fd.append("file", importFile);
		const env = await runAction(`/projects/${projectId}/topics/import/preview`, fd);
		importBusy = false;
		if (env.kind === "template") {
			mappingCtx = env.context ?? {};
			const map: Record<string, string> = {};
			for (const [field, idx] of Object.entries(mappingCtx.column_map ?? {})) map[field] = String(idx);
			mapping = map;
			importStep = 2;
		}
	}
	async function confirmImport(e: SubmitEvent) {
		e.preventDefault();
		if (importBusy || !mappingCtx) return;
		if (!mapping.title || mapping.title === "-1") {
			toast.error("Select the title column.");
			return;
		}
		importBusy = true;
		const payload: Record<string, any> = { token: mappingCtx.token };
		for (const field of listOf<string>(mappingCtx.fields)) payload[`col_${field}`] = mapping[field] ?? "-1";
		const env = await runAction(`/projects/${projectId}/topics/import`, payload);
		importBusy = false;
		if (env.kind === "template") {
			resultSummary = env.context?.summary ?? {};
			resultName = String(env.context?.filename || "Pasted text");
			importStep = 3;
			emitRefresh("refresh");
		}
	}
	function finishImport() {
		importOpen = false;
		emitRefresh("refresh");
	}
</script>

<PageHeader title="Topics" eyebrow={`Write · ${project.name || "Website"}`} subtitle={`${locInt(total)} items · ${project.name || ""}`}>
	<Button variant="ghost" size="sm" href={`/projects/${projectId}?tab=topics`}>
		<ArrowLeft class="size-4" /> Back to project
	</Button>
	<Button variant="ghost" size="sm" onclick={openImport}><Upload class="size-4" /> CSV / Bulk</Button>
	<Button size="sm" onclick={openAdd}><Plus class="size-4" /> Topic</Button>
</PageHeader>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-4" aria-busy="true">
		<div class="h-9 w-full max-w-xl rounded-[10px] bg-muted"></div>
		<div class="h-72 rounded-xl border border-border bg-card"></div>
	</div>
{:else}
	<div class="flex flex-col gap-3">
		<form class="flex flex-wrap items-center gap-2" onsubmit={(e) => { e.preventDefault(); go({ q: search, page: 1 }); }}>
			<div class="relative w-full sm:w-64">
				<Search class="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
				<Input bind:value={search} type="search" placeholder="Search by title or keyword…" aria-label="Search topics" class="h-9 ps-9" />
			</div>
			<div class="w-44">
				<SelectField value={statusFilter} options={STATUS_OPTIONS} placeholder="All statuses" class="h-9" onchange={(v) => go({ status: v, page: 1 })} />
			</div>
			<Button type="submit" variant="ghost" size="sm">Search</Button>
			{#if q || statusFilter}
				<Button type="button" variant="ghost" size="sm" class="text-destructive" onclick={() => navigate(`/projects/${projectId}/topics`)}>Clear</Button>
			{/if}
		</form>

		<div class="flex flex-wrap items-center gap-1.5">
			<button
				type="button"
				class={`rounded-[8px] px-2.5 py-1.5 text-xs font-medium transition-colors ${!statusFilter ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted"}`}
				onclick={() => go({ status: "", page: 1 })}
			>
				All ({allCount})
			</button>
			{#each statuses as s (s)}
				<button
					type="button"
					class={`rounded-[8px] px-2.5 py-1.5 text-xs font-medium transition-colors ${statusFilter === s ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted"}`}
					onclick={() => go({ status: s, page: 1 })}
				>
					{statusLabel(s)} ({counts[s] ?? 0})
				</button>
			{/each}
		</div>

		<div class="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
			<span>Sort:</span>
			{#each SORTS as s (s.key)}
				<button
					type="button"
					class={`rounded-[8px] px-2 py-1 font-medium transition-colors ${sort === s.key ? "bg-secondary text-secondary-foreground" : "hover:bg-muted"}`}
					onclick={() => go({ sort: s.key, page: 1 })}
				>
					{s.label}
				</button>
			{/each}
		</div>

		{#if selected.size}
			<div class="flex flex-wrap items-center gap-2 rounded-[10px] border border-primary/20 bg-primary/5 px-3 py-2 text-xs font-medium text-primary">
				<span>{selected.size} selected —</span>
				<Button size="xs" onclick={() => bulk("generate")}>Generate article</Button>
				<Button variant="ghost" size="xs" onclick={() => bulk("retry")}>Retry</Button>
				<Button variant="ghost" size="xs" onclick={() => bulk("plan")}>Reset to planned</Button>
				<Button variant="ghost" size="xs" class="text-warning hover:text-warning" onclick={() => bulk("cancel")}>Cancel</Button>
			</div>
		{/if}

		<section class="surface overflow-hidden">
			{#if topics.length}
				<div class="overflow-x-auto">
					<table class="w-full text-sm">
						<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
							<tr>
								<th class="w-9 px-3 py-2"><Checkbox checked={allSelected} onCheckedChange={toggleAll} aria-label="Select all topics" /></th>
								<th class="px-3 py-2 font-medium">Title</th>
								<th class="hidden px-3 py-2 font-medium md:table-cell">Keyword</th>
								<th class="hidden px-3 py-2 font-medium lg:table-cell">Pillar/Cluster</th>
								<th class="px-3 py-2 font-medium">Status</th>
								<th class="hidden px-3 py-2 font-medium sm:table-cell">Priority</th>
								<th class="px-3 py-2 text-end font-medium">Operation</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-border">
							{#each topics as t (t.id)}
								<tr class="align-middle transition-colors hover:bg-muted/30">
									<td class="px-3 py-2.5"><Checkbox checked={selected.has(String(t.id))} onCheckedChange={() => toggle(String(t.id))} aria-label={`Select ${t.title}`} /></td>
									<td class="max-w-56 px-3 py-2.5">
										<p class="truncate font-semibold">{t.title}</p>
										{#if t.type}<Badge variant="secondary" class="mt-0.5 rounded-md px-1.5 py-0 text-[0.65rem]">{t.type}</Badge>{/if}
									</td>
									<td class="hidden px-3 py-2.5 text-xs md:table-cell">{t.keyword || "—"}</td>
									<td class="hidden max-w-36 px-3 py-2.5 text-xs lg:table-cell">
										<p class="truncate text-muted-foreground">{t.pillar || "—"}{#if t.cluster} / {t.cluster}{/if}</p>
									</td>
									<td class="px-3 py-2.5"><StatusBadge status={t.status} /></td>
									<td class="hidden px-3 py-2.5 text-xs tabular-nums sm:table-cell">{toInt(t.priority)}</td>
									<td class="whitespace-nowrap px-3 py-2.5 text-end">
										<div class="flex items-center justify-end gap-1">
											{#if ["planned", "failed", "cancelled"].includes(String(t.status))}
												<Button variant="ghost" size="sm" class="text-primary" onclick={() => writeTopic(t)}>Generate</Button>
											{:else if t.articleId}
												<Button variant="ghost" size="sm" href={`/projects/${projectId}/articles/${t.articleId}/workspace`}>Article</Button>
											{/if}
											<DropdownMenu.Root>
												<DropdownMenu.Trigger>
													{#snippet child({ props })}
														<button {...props} type="button" class="grid size-7 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground" aria-label="More actions">
															<MoreHorizontal class="size-4" />
														</button>
													{/snippet}
												</DropdownMenu.Trigger>
												<DropdownMenu.Content align="end" class="w-44">
													{#if ["planned", "queued", "planning", "outline_ready", "writing"].includes(String(t.status))}
														<DropdownMenu.Item onSelect={() => cancelTopic(t)}>Cancel</DropdownMenu.Item>
													{/if}
													<DropdownMenu.Item onSelect={() => distributeTopic(t)}>Distribute</DropdownMenu.Item>
													<DropdownMenu.Item onSelect={() => deleteTopic(t)} class="text-destructive focus:text-destructive">Delete</DropdownMenu.Item>
												</DropdownMenu.Content>
											</DropdownMenu.Root>
										</div>
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{:else}
				<div class="p-4">
					<Empty title="No topic found" hint="Add the first topic or use CSV import.">
						<Button size="sm" onclick={openAdd}><Plus class="size-4" /> New topic</Button>
					</Empty>
				</div>
			{/if}
		</section>

		{#if pages > 1}
			<div class="flex flex-wrap items-center gap-1.5">
				{#if page > 1}
					<Button variant="ghost" size="sm" onclick={() => go({ page: page - 1 })}>Previous</Button>
				{/if}
				{#each Array.from({ length: pages }, (_, i) => i + 1) as p (p)}
					<Button variant={p === page ? "default" : "ghost"} size="sm" class="h-7 min-w-7 px-2 text-xs" onclick={() => go({ page: p })}>{p}</Button>
				{/each}
				{#if page < pages}
					<Button variant="ghost" size="sm" onclick={() => go({ page: page + 1 })}>Next</Button>
				{/if}
			</div>
		{/if}
	</div>
{/if}

<Modal bind:open={addOpen} title="New topic" description="The more precise the title, the better the output.">
	<form onsubmit={submitAdd} class="flex flex-col gap-4">
		<div class="flex flex-col gap-1.5">
			<Label for="topic-title">Topic title <span class="text-destructive">*</span></Label>
			<Input id="topic-title" bind:value={addForm.title} placeholder="e.g. Best SEO practices in 2026" required autocomplete="off" />
		</div>
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<div class="flex flex-col gap-1.5">
				<Label for="topic-keyword">Keyword</Label>
				<Input id="topic-keyword" bind:value={addForm.keyword} autocomplete="off" />
			</div>
			<div class="flex flex-col gap-1.5">
				<Label for="topic-type">Type</Label>
				<SelectField bind:value={addForm.type} options={TYPE_OPTIONS} />
			</div>
		</div>
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<div class="flex flex-col gap-1.5"><Label for="topic-pillar">Pillar</Label><Input id="topic-pillar" bind:value={addForm.pillar} /></div>
			<div class="flex flex-col gap-1.5"><Label for="topic-cluster">Cluster</Label><Input id="topic-cluster" bind:value={addForm.cluster} /></div>
		</div>
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<div class="flex flex-col gap-1.5"><Label for="topic-priority">Priority</Label><Input id="topic-priority" type="number" min="0" bind:value={addForm.priority} /></div>
			<div class="flex flex-col gap-1.5"><Label for="topic-week">Week</Label><Input id="topic-week" type="number" bind:value={addForm.week} placeholder="Optional" /></div>
		</div>
		<div class="flex flex-col gap-1.5"><Label for="topic-url">Published URL</Label><Input id="topic-url" bind:value={addForm.url} placeholder="Optional" dir="ltr" /></div>
		{#if addError}<p class="rounded-[10px] border border-destructive/25 bg-destructive/5 px-3 py-2 text-sm text-destructive" role="alert">{addError}</p>{/if}
		<div class="flex justify-end gap-2 pt-1">
			<Button type="button" variant="ghost" onclick={() => (addOpen = false)}>Cancel</Button>
			<Button type="submit" disabled={addBusy}>{addBusy ? "Adding…" : "Add"}</Button>
		</div>
	</form>
</Modal>

<Modal bind:open={importOpen} title="Bulk add topics" description="Paste rows or upload a CSV / TSV file." class="sm:max-w-2xl">
	<div class="flex flex-col gap-5">
		<ol class="flex items-center gap-2 text-xs font-medium">
			<li class={`rounded-lg px-2.5 py-1 ${importStep === 1 ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"}`}>1. Paste or upload</li>
			<li class={`rounded-lg px-2.5 py-1 ${importStep === 2 ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"}`}>2. Map columns</li>
			<li class={`rounded-lg px-2.5 py-1 ${importStep === 3 ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"}`}>3. Done</li>
		</ol>

		{#if importStep === 1}
			<form onsubmit={previewImport} class="flex flex-col gap-4">
				<div class="flex flex-col gap-1.5">
					<Label for="import-text">Paste text</Label>
					<Textarea id="import-text" bind:value={importText} rows={7} dir="auto" class="font-mono text-xs leading-relaxed" placeholder="Title | Keyword | Pillar | Cluster | Type | Priority&#10;…or a full CSV with header (e.g. Week,Title,Keyword,Related Pillar,…)" />
				</div>
				<div class="flex items-center gap-2 text-xs text-muted-foreground"><span class="h-px flex-1 bg-border"></span>or<span class="h-px flex-1 bg-border"></span></div>
				<div class="flex flex-col gap-1.5">
					<Label for="import-file">Upload a CSV / TSV file</Label>
					<Input id="import-file" type="file" accept=".csv,.tsv,.txt,text/csv,text/tab-separated-values" onchange={(e) => (importFile = (e.currentTarget as HTMLInputElement).files?.[0] ?? null)} />
				</div>
				<div class="flex justify-end gap-2">
					<Button type="button" variant="ghost" onclick={() => (importOpen = false)}>Cancel</Button>
					<Button type="submit" disabled={importBusy}>{importBusy ? "Reading…" : "Preview and map columns"}</Button>
				</div>
			</form>
		{:else if importStep === 2 && mappingCtx}
			<form onsubmit={confirmImport} class="flex flex-col gap-4">
				<div class="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
					<span><strong class="text-foreground">{mappingCtx.filename || "Pasted text"}</strong> — {mappingCtx.row_count} topics</span>
					<span class="flex gap-1.5">
						<Badge variant="secondary" class="rounded-md">{mappingCtx.has_header ? "Has header" : "No header"}</Badge>
						<Badge variant="secondary" class="rounded-md">{mappingCtx.delimiter === "\t" ? "Delimiter: Tab" : `Delimiter: ${mappingCtx.delimiter}`}</Badge>
					</span>
				</div>
				{#if mappingCtx.data_preview?.length}
					<div class="overflow-x-auto rounded-xl border border-border">
						<table class="w-full text-xs">
							<thead><tr class="border-b border-border bg-muted/50"><th class="px-2 py-1.5 text-start font-medium">#</th>{#each listOf<Record<string, any>>(mappingCtx.columns).slice(0, 5) as c (c.index)}<th class="max-w-24 px-2 py-1.5 text-start font-medium"><p class="truncate">{c.name}</p></th>{/each}</tr></thead>
							<tbody class="divide-y divide-border">
								{#each listOf<string[]>(mappingCtx.data_preview) as row, i (i)}
									<tr>
										<td class="px-2 py-1.5 text-muted-foreground">{i + (mappingCtx.has_header ? 2 : 1)}</td>
										{#each row.slice(0, 5) as cell, j (j)}<td class="max-w-24 truncate px-2 py-1.5">{cell || "—"}</td>{/each}
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{/if}
				<div class="grid grid-cols-1 gap-x-4 gap-y-3 sm:grid-cols-2">
					{#each listOf<string>(mappingCtx.fields) as field (field)}
						<div class="flex flex-col gap-1.5">
							<Label for={`map-${field}`} class="text-xs">{mappingCtx.field_labels?.[field] ?? field}</Label>
							<select id={`map-${field}`} class="h-9 w-full rounded-[10px] border border-input bg-card px-3 text-sm outline-none focus-visible:border-ring" bind:value={mapping[field]}>
								<option value="-1">— Ignore —</option>
								{#each listOf<Record<string, any>>(mappingCtx.columns) as c (c.index)}
									<option value={String(c.index)}>{c.name}{#if c.samples} · {listOf(c.samples).join(", ")}{/if}</option>
								{/each}
							</select>
						</div>
					{/each}
				</div>
				<div class="flex justify-between gap-2">
					<Button type="button" variant="ghost" onclick={() => (importStep = 1)}>Back</Button>
					<Button type="submit" disabled={importBusy}>{importBusy ? "Adding…" : `Add ${mappingCtx.row_count} topics`}</Button>
				</div>
			</form>
		{:else if importStep === 3 && resultSummary}
			<div class="flex flex-col gap-4">
				<p class="text-sm font-semibold">Add result — {resultName}</p>
				<div class="grid grid-cols-3 gap-2 text-center">
					<div class="rounded-xl border border-border bg-muted/40 py-3"><p class="text-2xl font-bold text-success">{toInt(resultSummary.created)}</p><p class="text-xs text-muted-foreground">Added</p></div>
					<div class="rounded-xl border border-border bg-muted/40 py-3"><p class="text-2xl font-bold">{toInt(resultSummary.skipped)}</p><p class="text-xs text-muted-foreground">Duplicate</p></div>
					<div class="rounded-xl border border-border bg-muted/40 py-3"><p class="text-2xl font-bold {toInt(resultSummary.error_count) ? "text-destructive" : ""}">{toInt(resultSummary.error_count)}</p><p class="text-xs text-muted-foreground">Error</p></div>
				</div>
				{#if resultSummary.errors?.length}
					<div class="max-h-48 overflow-y-auto rounded-xl border border-border">
						<table class="w-full text-xs">
							<tbody class="divide-y divide-border">
								{#each resultSummary.errors as err (err.row)}
									<tr><td class="w-16 px-3 py-1.5 text-muted-foreground">{err.row}</td><td class="px-3 py-1.5">{err.reason}</td></tr>
								{/each}
							</tbody>
						</table>
					</div>
				{/if}
				<div class="flex justify-end"><Button type="button" onclick={finishImport}><CheckCircle2 class="size-4" /> Finish</Button></div>
			</div>
		{/if}
	</div>
</Modal>
