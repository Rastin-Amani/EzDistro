<script lang="ts">
	import { ChevronDown, Save, FlaskConical, LoaderCircle, CheckCircle2, CircleAlert } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import { Textarea } from "$lib/components/ui/textarea";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import Modal from "$lib/components/app/Modal.svelte";
	import { act, getPartial, isErrorEnvelope, runAction } from "$lib/api";
	import { navigate } from "$lib/router.svelte";
	import { emitRefresh } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, locDt } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let promptTypes = $derived<Record<string, string>>(ctx.prompt_types ?? {});
	let prompts = $derived(listOf<Record<string, any>>(ctx.prompts));
	let history = $derived<Record<string, Record<string, any>[]>>(ctx.history ?? {});
	let variables = $derived<Record<string, string>>(ctx.variables ?? {});
	let topics = $derived(listOf<Record<string, any>>(ctx.topics));
	let activePtype = $derived(String(ctx.active_ptype || Object.keys(promptTypes)[0] || ""));

	const GROUPS: { label: string; types: string[] }[] = [
		{ label: "Voice & rules", types: ["brand_voice", "seo_content_contract", "output_validation"] },
		{ label: "Research", types: ["research_system", "research_user"] },
		{ label: "Outline", types: ["outline_system", "outline_user"] },
		{ label: "Sections", types: ["section_system", "section_user"] },
		{ label: "Metadata", types: ["metadata_system", "metadata_user"] },
		{ label: "Quality & repair", types: ["article_qa_system", "article_qa_user", "article_repair_system", "article_repair_user"] },
		{ label: "Images", types: ["image_plan_system", "image_plan_user"] },
		{ label: "Distribution", types: ["distribution_system", "distribution_user", "distribution_draft_system", "distribution_draft_user"] },
		{ label: "Parasite", types: ["parasite_plan_system", "parasite_plan_user", "parasite_draft_system", "parasite_draft_user"] },
		{ label: "Other", types: ["internal_linking", "content_refresh_system"] },
		{ label: "Legacy", types: ["seo_rules", "validation"] },
	];

	let flatTypes = $derived(
		GROUPS.flatMap((g) => g.types.filter((t) => t in promptTypes).map((t) => ({ value: t, label: promptTypes[t] }))),
	);
	let active = $derived(prompts.find((p) => p.type === activePtype && p.active));
	let versions = $derived(history[activePtype] ?? []);
	let nextVer = $derived((Number(active?.version) || 0) + 1);

	let content = $state("");
	$effect(() => {
		content = String(active?.content || "");
	});

	let saving = $state(false);
	async function savePrompt(e: SubmitEvent) {
		e.preventDefault();
		if (saving) return;
		saving = true;
		const env = await act(`/projects/${projectId}/prompts`, { [activePtype]: content });
		saving = false;
		if (!isErrorEnvelope(env)) emitRefresh("refresh");
	}

	function pickType(value: string) {
		navigate(`/projects/${projectId}?tab=prompts&ptype=${encodeURIComponent(value)}`);
	}

	// Version actions
	async function activate(v: Record<string, any>) {
		if (!v.active) {
			const ok = await confirmDialog({ title: "Activate this version?", description: "The previous version is deactivated.", confirmLabel: "Activate" });
			if (!ok) return;
		}
		await act(`/projects/${projectId}/prompts/${activePtype}/activate`, { version_id: v.id });
	}
	async function duplicate(v: Record<string, any>) {
		await act(`/projects/${projectId}/prompts/${activePtype}/duplicate`, { version_id: v.id });
	}

	// Compare modal
	let compareOpen = $state(false);
	let compareCtx = $state<Record<string, any> | null>(null);
	async function compare(v: Record<string, any>) {
		const other = versions.find((x) => x.id !== v.id);
		if (!other) return;
		compareCtx = { va: v, vb: other, ptype: activePtype };
		compareOpen = true;
		const env = await getPartial(`/projects/${projectId}/prompts/compare?ptype=${encodeURIComponent(activePtype)}&a=${encodeURIComponent(String(v.id))}&b=${encodeURIComponent(String(other.id))}`);
		if (env.kind === "template") compareCtx = env.context ?? compareCtx;
	}

	// Tester
	let testOpen = $state(false);
	let testForm = $state({ topic_id: "", model_role: "outline" });
	let testing = $state(false);
	let testResult = $state<Record<string, any> | null>(null);
	let testError = $state("");

	const ROLE_OPTIONS = [
		{ value: "outline", label: "Outline" },
		{ value: "section", label: "Section" },
		{ value: "meta", label: "Meta" },
		{ value: "review", label: "Review" },
	];
	let topicOptions = $derived([
		{ value: "", label: "— No topic —" },
		...topics.map((t) => ({ value: String(t.id), label: String(t.title || t.id) })),
	]);

	// Keep any currently selected topic even if it's not in the first 50.
	let topicFilter = $derived(String(ctx.project?.id ?? ""));

	async function runTest(e: SubmitEvent) {
		e.preventDefault();
		if (testing) return;
		testing = true;
		testError = "";
		testResult = null;
		const env = await runAction(`/projects/${projectId}/prompts/test`, {
			ptype: activePtype,
			content,
			topic_id: testForm.topic_id,
			model_role: testForm.model_role,
		});
		testing = false;
		if (env.kind === "template") {
			testResult = env.context?.result ?? {};
		} else if (env.kind === "error") {
			testError = env.message || "Prompt test failed.";
		}
	}
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">Prompts</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
		Edit one prompt at a time. Saving always creates a new version — the active one is used until you activate another.
	</p>
</div>

<div class="flex flex-col gap-4">
	<div class="flex flex-wrap items-end gap-3">
		<div class="w-full min-w-0 sm:w-80">
			<label class="mb-1.5 block text-xs font-medium" for="ptype-select">Prompt type</label>
			<SelectField
				id="ptype-select"
				value={activePtype}
				options={flatTypes}
				onchange={pickType}
			/>
		</div>
		{#if active}
			<Badge variant="secondary" class="bg-success/12 text-success">Active: v{active.version}</Badge>
		{:else}
			<Badge variant="secondary" class="bg-warning/15 text-warning">Using the global default</Badge>
		{/if}
	</div>

	<section class="surface overflow-hidden">
		<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">{promptTypes[activePtype] ?? activePtype}</h3>
			{#if versions.length > 1}
				<span class="text-xs tabular-nums text-muted-foreground">{versions.length} versions</span>
			{/if}
		</div>

		<div class="flex flex-col gap-4 p-5">
			<form class="flex flex-col gap-2" onsubmit={savePrompt}>
				<label class="text-[0.8125rem] font-medium" for="prompt-content">Prompt text</label>
				<Textarea
					id="prompt-content"
					class="min-h-48 font-mono text-[0.8125rem] leading-relaxed"
					rows={8}
					bind:value={content}
				/>
				<p class="text-xs leading-relaxed text-muted-foreground">Saving creates version v{nextVer}. Variables appear in the reference below.</p>
				<div class="flex items-center justify-end">
					<Button type="submit" size="sm" disabled={saving}>
						{#if saving}<LoaderCircle class="size-3.5 animate-spin" />{:else}<Save class="size-3.5" />{/if}
						Save as v{nextVer}
					</Button>
				</div>
			</form>

			<!-- Tester -->
			<div class="border-t border-border pt-3">
				<button type="button" class="flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground" onclick={() => (testOpen = !testOpen)}>
					<FlaskConical class="size-3.5" />
					Test this prompt without saving
				</button>
				{#if testOpen}
					<form class="mt-3 grid grid-cols-1 gap-4 sm:grid-cols-4" onsubmit={runTest}>
						<div class="sm:col-span-2">
							<label class="mb-1.5 block text-xs font-medium" for="test-topic">Topic</label>
							<SelectField id="test-topic" value={testForm.topic_id} options={topicOptions} onchange={(v) => (testForm.topic_id = v)} />
						</div>
						<div>
							<label class="mb-1.5 block text-xs font-medium" for="test-role">Model role</label>
							<SelectField id="test-role" value={testForm.model_role} options={ROLE_OPTIONS} onchange={(v) => (testForm.model_role = v)} />
						</div>
						<div class="self-end">
							<Button type="submit" size="sm" class="w-full" disabled={testing}>
								{#if testing}<LoaderCircle class="size-3.5 animate-spin" />{/if}
								Test prompt
							</Button>
						</div>
					</form>

					{#if testError}
						<div class="mt-3 flex items-start gap-2 rounded-[10px] border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
							<CircleAlert class="mt-0.5 size-3.5 shrink-0" />
							{testError}
						</div>
					{/if}

					{#if testResult}
						<div class="mt-3 flex flex-col gap-3 rounded-[10px] border border-border p-3 text-xs">
							<div class="flex flex-wrap items-center gap-2">
								<Badge variant="secondary" class={testResult.validation?.ok === true ? "bg-success/12 text-success" : testResult.validation?.ok === false ? "bg-destructive/10 text-destructive" : ""}>
									{#if testResult.validation?.ok === true}<CheckCircle2 class="mr-1 size-3.5" />{/if}
									{testResult.validation?.ok === true ? "Validation: passed" : testResult.validation?.ok === false ? "Validation: failed" : "No validation"}
								</Badge>
								<span class="text-muted-foreground" dir="ltr">{testResult.model ?? ""}</span>
								<span class="text-muted-foreground">Latency: {testResult.latency_ms ?? 0}ms</span>
								<span class="text-muted-foreground">Tokens: {testResult.usage?.completion_tokens ?? 0}</span>
							</div>
							{#if listOf<Record<string, any>>(testResult.validation?.issues).length}
								<ul class="flex flex-col gap-1 text-destructive">
									{#each listOf<Record<string, any>>(testResult.validation.issues) as issue, i (i)}
										<li>{issue.message}</li>
									{/each}
								</ul>
							{/if}
							<div>
								<p class="mb-1 font-bold text-muted-foreground">Rendered prompt</p>
								<pre class="max-h-48 overflow-auto whitespace-pre-wrap rounded-[8px] bg-muted/60 p-3 font-mono text-[0.7rem] leading-relaxed" dir="auto">{testResult.rendered ?? ""}</pre>
							</div>
							<div>
								<p class="mb-1 font-bold text-muted-foreground">Model response</p>
								<pre class="max-h-64 overflow-auto whitespace-pre-wrap rounded-[8px] bg-muted/60 p-3 font-mono text-[0.7rem] leading-relaxed" dir="auto">{testResult.response ?? ""}</pre>
							</div>
						</div>
					{/if}
				{/if}
			</div>

			<!-- Version history -->
			{#if versions.length > 1}
				<details class="border-t border-border pt-3" open>
					<summary class="cursor-pointer select-none text-xs font-medium text-muted-foreground">Version history ({versions.length})</summary>
					<div class="mt-3 overflow-x-auto rounded-[10px] border border-border">
						<table class="w-full text-xs">
							<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
								<tr>
									<th class="px-3 py-2 font-medium">Version</th>
									<th class="px-3 py-2 font-medium">Author</th>
									<th class="hidden px-3 py-2 font-medium sm:table-cell">Time</th>
									<th class="px-3 py-2 font-medium">Status</th>
									<th class="px-3 py-2 font-medium">Actions</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each versions as v (v.id)}
									<tr class={v.active ? "bg-primary/5" : ""}>
										<td class="px-3 py-2 font-mono">v{v.version}</td>
										<td class="px-3 py-2">{v.updatedBy || "—"}</td>
										<td class="hidden whitespace-nowrap px-3 py-2 text-muted-foreground sm:table-cell">{locDt(v.created)}</td>
										<td class="px-3 py-2">
											{#if v.active}
												<Badge variant="secondary" class="bg-success/12 text-success text-[0.65rem]">Active</Badge>
											{:else}
												<Badge variant="secondary" class="text-[0.65rem]">Inactive</Badge>
											{/if}
										</td>
										<td class="whitespace-nowrap px-3 py-2">
											{#if !v.active}
												<Button variant="ghost" size="sm" class="h-7 px-2 text-xs text-primary" onclick={() => activate(v)}>Activate</Button>
											{/if}
											<Button variant="ghost" size="sm" class="h-7 px-2 text-xs" onclick={() => duplicate(v)} title="Copy as a new (inactive) version">Duplicate</Button>
											{#if versions.some((other) => other.id !== v.id)}
												<Button variant="ghost" size="sm" class="h-7 px-2 text-xs" onclick={() => compare(v)}>Compare</Button>
											{/if}
										</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				</details>
			{/if}
		</div>
	</section>

	<!-- Variables reference -->
	<section class="surface overflow-hidden">
		<details>
			<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3.5">
				<span class="mono-label text-muted-foreground">Available variables</span>
				<ChevronDown class="ms-auto size-4 shrink-0 text-muted-foreground" />
			</summary>
			<div class="grid grid-cols-1 gap-x-4 gap-y-1.5 border-t border-border p-5 text-xs sm:grid-cols-2">
				{#each Object.entries(variables) as [name, desc] (name)}
					<code class="rounded bg-muted/60 px-2 py-1 font-mono" dir="ltr">{`{{ ${name} }}`}</code>
					<span class="leading-relaxed text-muted-foreground">{desc}</span>
				{/each}
			</div>
		</details>
	</section>
</div>

<Modal bind:open={compareOpen} title={`Compare versions — ${activePtype}`} class="sm:max-w-4xl">
	{#if compareCtx}
		<div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
			{#each [compareCtx.va, compareCtx.vb] as v, i (i)}
				<div class="min-w-0 rounded-[10px] border border-border p-3">
					<p class="mb-1 text-xs font-bold">
						Version v{v?.version ?? "?"} <span class="font-normal text-muted-foreground">{v?.created ? locDt(v.created) : ""}</span>
					</p>
					<pre class="max-h-96 overflow-auto whitespace-pre-wrap rounded-[8px] bg-muted/60 p-3 font-mono text-xs" dir="auto">{v?.content ?? "—"}</pre>
				</div>
			{/each}
		</div>
	{/if}
	{#snippet footer()}
		<Button variant="outline" size="sm" onclick={() => (compareOpen = false)}>Close</Button>
	{/snippet}
</Modal>
