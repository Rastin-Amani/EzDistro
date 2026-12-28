<script lang="ts">
	import { Plus, Upload, Search, MoreHorizontal, LoaderCircle, FileText, CheckCircle2 } from "@lucide/svelte";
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
	import { act, runAction, isErrorEnvelope, getPartial } from "$lib/api";
	import { navigate, router } from "$lib/router.svelte";
	import { emitRefresh } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, toInt, toOptions } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	const STATUSES = ["planned", "queued", "planning", "outline_ready", "writing", "review", "publishing", "published", "failed", "cancelled"];
	const STATUS_OPTIONS = [
		{ value: "", label: "All statuses" },
		...STATUSES.map((s) => ({
			value: s,
			label: s.split("_").map((w) => w[0].toUpperCase() + w.slice(1)).join(" "),
		})),
	];
	const TYPE_OPTIONS = [
		{ value: "article", label: "Article" },
		{ value: "pillar_page", label: "Pillar page" },
		{ value: "guide", label: "Guide" },
		{ value: "news", label: "News" },
	];

	let topics = $derived(listOf<Record<string, any>>(ctx.topics));
	let q = $state("");
	let status = $state("");

	$effect(() => {
		q = String(ctx.q || "");
		status = String(ctx.status_filter || "");
	});

	function applyFilters() {
		const params = new URLSearchParams();
		params.set("tab", "topics");
		if (q.trim()) params.set("q", q.trim());
		if (status) params.set("status", status);
		navigate(`/projects/${projectId}?${params.toString()}`);
	}

	function clearFilters() {
		navigate(`/projects/${projectId}?tab=topics`);
	}

	const bulk = $state<{ open: boolean; selected: Set<string>; action: string }>({ open: false, selected: new Set(), action: "generate" });

	function toggleSelect(id: string, checked: boolean) {
		const next = new Set(bulk.selected);
		if (checked) next.add(id);
		else next.delete(id);
		bulk.selected = next;
	}

	async function runBulk(action: string) {
		if (!bulk.selected.size) return;
		bulk.action = action;
		if (action === "cancel") {
			const ok = await confirmDialog({ title: `Cancel ${bulk.selected.size} topics?`, confirmLabel: "Cancel topics", destructive: true });
			if (!ok) return;
		}
		const env = await act(`/projects/${projectId}/topics/bulk`, { action, topic_ids: Array.from(bulk.selected).join(",") });
		if (!isErrorEnvelope(env)) bulk.selected = new Set();
	}

	// Add topic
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

	// Import modal
	let importOpen = $state(false);
	let importStep = $state<1 | 2 | 3>(1);
	let importBusy = $state(false);
	let importFile = $state<File | null>(null);
	let importText = $state("");
	let importPayload = $state<Record<string, any>>({});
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

<div class="mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="text-xl font-bold tracking-[-0.02em]">Topics</h2>
		<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Plan and generate articles. Search, filter by status, or add a topic.</p>
	</div>
</div>

<div class="mb-4 flex flex-wrap items-center gap-3">
	<form class="flex min-w-0 flex-1 flex-wrap items-center gap-2" onsubmit={(e) => { e.preventDefault(); applyFilters(); }}>
		<div class="relative w-full max-w-72">
			<Search class="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
			<Input bind:value={q} type="search" placeholder="Search by title or keyword…" aria-label="Search topics" class="h-9 ps-9" />
		</div>
		<div class="w-full max-w-44">
			<SelectField bind:value={status} options={STATUS_OPTIONS} placeholder="All statuses" class="h-9" onchange={applyFilters} />
		</div>
		<Button type="submit" variant="ghost" size="sm">Search</Button>
		{#if q || status}
			<Button type="button" variant="ghost" size="sm" class="text-destructive" onclick={clearFilters}>Clear</Button>
		{/if}
	</form>
	<div class="flex items-center gap-2">
		<Button variant="ghost" size="sm" onclick={openImport}><Upload class="size-4" /> Import CSV</Button>
		<Button size="sm" onclick={openAdd}><Plus class="size-4" /> Add topic</Button>
	</div>
</div>

{#if bulk.selected.size > 0}
	<div class="mb-3 flex flex-wrap items-center gap-2 rounded-xl border border-primary/25 bg-primary/5 px-3.5 py-2.5 text-xs font-medium text-primary">
		<span>{bulk.selected.size} selected</span>
		<Button size="xs" onclick={() => runBulk("generate")}>Generate</Button>
		<Button size="xs" variant="outline" onclick={() => runBulk("retry")}>Retry</Button>
		<Button size="xs" variant="outline" onclick={() => runBulk("plan")}>Reset to planned</Button>
		<Button size="xs" variant="outline" onclick={() => runBulk("cancel")}>Cancel</Button>
		<Button size="xs" variant="ghost" class="ms-auto" onclick={() => (bulk.selected = new Set())}>Clear selection</Button>
	</div>
{/if}

{#if topics.length}
	<section class="overflow-hidden rounded-xl border border-border bg-card">
		<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">Topics</h3>
			<span class="text-xs tabular-nums text-muted-foreground">{topics.length}</span>
		</div>
		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead>
					<tr class="border-b border-border text-start text-xs uppercase tracking-[0.073em] text-muted-foreground">
						<th class="w-9 px-4 py-2.5">
							<Checkbox
								checked={topics.length > 0 && topics.every((t) => bulk.selected.has(t.id))}
								onCheckedChange={(v) => {
									bulk.selected = v ? new Set(topics.map((t) => String(t.id))) : new Set();
								}}
								aria-label="Select all topics"
							/>
						</th>
						<th class="px-2 py-2.5 text-start font-normal">Title</th>
						<th class="hidden px-3 py-2.5 text-start font-normal sm:table-cell">Keyword</th>
						<th class="hidden px-3 py-2.5 text-start font-normal lg:table-cell">Pillar / cluster</th>
						<th class="px-2 py-2.5 text-start font-normal sm:px-3">Status</th>
						<th class="hidden px-3 py-2.5 text-start font-normal md:table-cell">Priority</th>
						<th class="px-4 py-2.5 text-end font-normal"><span class="sr-only">Actions</span></th>
					</tr>
				</thead>
				<tbody class="divide-y divide-border">
					{#each topics as t (t.id)}
						<tr class="align-middle transition-colors hover:bg-muted/35">
							<td class="px-4 py-3">
								<Checkbox checked={bulk.selected.has(t.id)} onCheckedChange={(v) => toggleSelect(t.id, !!v)} aria-label={`Select ${t.title}`} />
							</td>
							<td class="max-w-36 px-2 py-3 sm:max-w-64">
								<p class="truncate font-medium">{t.title}</p>
								{#if t.type}<Badge variant="secondary" class="mt-1 rounded-md bg-muted px-1.5 py-0 text-xs font-medium text-muted-foreground">{t.type}</Badge>{/if}
							</td>
							<td class="hidden px-3 py-3 text-xs text-muted-foreground sm:table-cell">{t.keyword || "—"}</td>
							<td class="hidden max-w-36 px-3 py-3 text-xs text-muted-foreground lg:table-cell">
								<p class="truncate">{t.pillar || "—"}{#if t.cluster} / {t.cluster}{/if}</p>
							</td>
							<td class="px-2 py-3 sm:px-3"><StatusBadge status={t.status} /></td>
							<td class="hidden px-3 py-3 text-xs tabular-nums text-muted-foreground md:table-cell">{toInt(t.priority)}</td>
							<td class="whitespace-nowrap px-2 py-3 text-end sm:px-4">
								<div class="flex items-center justify-end gap-1">
									{#if ["planned", "failed", "cancelled"].includes(t.status)}
										<Button variant="ghost" size="xs" class="text-primary" onclick={() => writeTopic(t)}>Write</Button>
									{/if}
									{#if t.articleId}
										<Button variant="ghost" size="xs" href={`/projects/${projectId}/articles/${t.articleId}`}>Article</Button>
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
											<DropdownMenu.Item onSelect={() => distributeTopic(t)}>Distribute</DropdownMenu.Item>
											{#if !["cancelled", "published"].includes(t.status)}
												<DropdownMenu.Item onSelect={() => cancelTopic(t)}>Cancel</DropdownMenu.Item>
											{/if}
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
	</section>
{:else}
	<Empty
		title={ctx.q || ctx.status_filter ? "No topics match these filters" : "No topics yet"}
		hint={ctx.q || ctx.status_filter ? "Try clearing a filter." : "Add a topic or import a Keyword Planner / research list."}
	>
		<Button size="sm" onclick={openAdd}><Plus class="size-4" /> Add topic</Button>
	</Empty>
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
				<Input id="topic-keyword" bind:value={addForm.keyword} placeholder="e.g. SEO tutorial" autocomplete="off" />
			</div>
			<div class="flex flex-col gap-1.5">
				<Label for="topic-type">Type</Label>
				<SelectField bind:value={addForm.type} options={TYPE_OPTIONS} />
			</div>
		</div>
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<div class="flex flex-col gap-1.5">
				<Label for="topic-pillar">Pillar</Label>
				<Input id="topic-pillar" bind:value={addForm.pillar} autocomplete="off" />
			</div>
			<div class="flex flex-col gap-1.5">
				<Label for="topic-cluster">Cluster</Label>
				<Input id="topic-cluster" bind:value={addForm.cluster} autocomplete="off" />
			</div>
		</div>
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<div class="flex flex-col gap-1.5">
				<Label for="topic-priority">Priority</Label>
				<Input id="topic-priority" type="number" min="0" bind:value={addForm.priority} />
			</div>
			<div class="flex flex-col gap-1.5">
				<Label for="topic-week">Week</Label>
				<Input id="topic-week" type="number" bind:value={addForm.week} placeholder="Optional" />
			</div>
		</div>
		<div class="flex flex-col gap-1.5">
			<Label for="topic-url">Published URL</Label>
			<Input id="topic-url" bind:value={addForm.url} placeholder="Optional" dir="ltr" autocomplete="off" />
		</div>
		{#if addError}<p class="rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2 text-sm text-destructive" role="alert">{addError}</p>{/if}
		<div class="flex justify-end gap-2 pt-1">
			<Button type="button" variant="ghost" onclick={() => (addOpen = false)}>Cancel</Button>
			<Button type="submit" disabled={addBusy}>{addBusy ? "Adding…" : "Add topic"}</Button>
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
				<div class="flex items-center gap-2 text-xs text-muted-foreground">
					<span class="h-px flex-1 bg-border"></span>or<span class="h-px flex-1 bg-border"></span>
				</div>
				<div class="flex flex-col gap-1.5">
					<Label for="import-file">Upload a CSV / TSV file</Label>
					<Input id="import-file" type="file" accept=".csv,.tsv,.txt,text/csv,text/tab-separated-values" onchange={(e) => (importFile = (e.currentTarget as HTMLInputElement).files?.[0] ?? null)} />
				</div>
				<p class="rounded-lg bg-muted/60 px-3 py-2 text-xs leading-relaxed text-muted-foreground">
					Each line is one topic. Columns are separated by <code>|</code> or Tab: Title | Keyword | Pillar | Cluster | Type | Priority. Headers are detected automatically; you can adjust the mapping next. Duplicate rows are skipped.
				</p>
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
							<thead>
								<tr class="border-b border-border bg-muted/50 text-xs uppercase tracking-[0.073em] text-muted-foreground">
									<th class="px-3 py-2 text-start font-normal">#</th>
									{#each listOf<Record<string, any>>(mappingCtx.columns).slice(0, 5) as c (c.index)}
										<th class="max-w-28 px-3 py-2 text-start font-normal"><p class="truncate">{c.name}</p></th>
									{/each}
								</tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each listOf<string[]>(mappingCtx.data_preview) as row, i (i)}
									<tr>
										<td class="px-3 py-2 text-muted-foreground">{i + (mappingCtx.has_header ? 2 : 1)}</td>
										{#each row.slice(0, 5) as cell, j (j)}
											<td class="max-w-28 truncate px-3 py-2">{cell || "—"}</td>
										{/each}
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{/if}
				<div class="grid grid-cols-1 gap-x-4 gap-y-3 sm:grid-cols-2">
					{#each listOf<string>(mappingCtx.fields).slice(0, 20) as field (field)}
						<div class="flex flex-col gap-1.5">
							<Label for={`map-${field}`} class="text-xs">{mappingCtx.field_labels?.[field] ?? field}</Label>
							<select
								id={`map-${field}`}
								class="h-9 w-full rounded-lg border border-input bg-card px-3 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/25"
								bind:value={mapping[field]}
							>
								<option value="-1">— Ignore —</option>
								{#each listOf<Record<string, any>>(mappingCtx.columns) as c (c.index)}
									<option value={String(c.index)}>{c.name}{#if c.samples} · {listOf(c.samples).join(", ")}{/if}</option>
								{/each}
							</select>
						</div>
					{/each}
				</div>
				<p class="text-xs leading-relaxed text-muted-foreground">Rows whose title or keyword already exists in the project (or in this file) are skipped automatically. All topics are added with the “Planned” status.</p>
				<div class="flex justify-between gap-2">
					<Button type="button" variant="ghost" onclick={() => (importStep = 1)}>Back</Button>
					<Button type="submit" disabled={importBusy}>{importBusy ? "Adding…" : `Add ${mappingCtx.row_count} topics`}</Button>
				</div>
			</form>
		{:else if importStep === 3 && resultSummary}
			<div class="flex flex-col gap-4">
				<p class="text-sm font-semibold">Add result — {resultName}</p>
				<div class="grid grid-cols-3 gap-2 text-center">
					<div class="rounded-xl border border-border bg-muted/40 py-3">
						<p class="text-2xl font-bold text-success">{toInt(resultSummary.created)}</p>
						<p class="text-xs text-muted-foreground">Added</p>
					</div>
					<div class="rounded-xl border border-border bg-muted/40 py-3">
						<p class="text-2xl font-bold">{toInt(resultSummary.skipped)}</p>
						<p class="text-xs text-muted-foreground">Duplicate (skipped)</p>
					</div>
					<div class="rounded-xl border border-border bg-muted/40 py-3">
						<p class="text-2xl font-bold {toInt(resultSummary.error_count) ? "text-destructive" : ""}">{toInt(resultSummary.error_count)}</p>
						<p class="text-xs text-muted-foreground">Error</p>
					</div>
				</div>
				{#if resultSummary.errors?.length}
					<div class="max-h-48 overflow-y-auto rounded-xl border border-border">
						<table class="w-full text-xs">
							<thead class="bg-muted/50 text-muted-foreground"><tr><th class="w-16 px-3 py-2 text-start font-normal">Row</th><th class="px-3 py-2 text-start font-normal">Reason</th></tr></thead>
							<tbody class="divide-y divide-border">
								{#each resultSummary.errors as err (err.row)}
									<tr><td class="px-3 py-2 text-muted-foreground">{err.row}</td><td class="px-3 py-2">{err.reason}</td></tr>
								{/each}
							</tbody>
						</table>
					</div>
				{/if}
				{#if resultSummary.coerced}
					<p class="text-xs leading-relaxed text-muted-foreground">{resultSummary.coerced} rows had a free-form type label and were added with the default type “Article”.</p>
				{/if}
				<div class="flex justify-end">
					<Button type="button" onclick={finishImport}><CheckCircle2 class="size-4" /> Finish</Button>
				</div>
			</div>
		{/if}
	</div>
</Modal>
