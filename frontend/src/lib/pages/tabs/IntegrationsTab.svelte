<script lang="ts">
	import { Plus, RefreshCw, MoreHorizontal, CheckCircle2, CircleAlert, LoaderCircle } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Label } from "$lib/components/ui/label";
	import { Badge } from "$lib/components/ui/badge";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Modal from "$lib/components/app/Modal.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPartial, isErrorEnvelope, runAction } from "$lib/api";
	import { emitRefresh } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, locDt } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let integrations = $derived(listOf<Record<string, any>>(ctx.integrations));
	let categories = $derived<Record<string, string>>(ctx.categories ?? {});
	let providerMeta = $derived<Record<string, any[]>>(ctx.provider_meta ?? {});
	let providerDefaults = $derived<Record<string, string>>(ctx.provider_defaults ?? {});
	let healthLabels = $derived<Record<string, string>>(ctx.health_labels ?? {});
	let parasiteConnections = $derived(listOf<Record<string, any>>(ctx.parasite_connections));

	let categoryOptions = $derived(Object.entries(categories).map(([value, label]) => ({ value, label })));

	function grouped(): { category: string; label: string; items: Record<string, any>[] }[] {
		return Object.entries(categories)
			.map(([category, label]) => ({
				category,
				label,
				items: integrations.filter((i) => i.category === category),
			}))
			.filter((g) => g.items.length > 0);
	}
	let groups = $derived(grouped());

	// ── Editor ─────────────────────────────────────────────────────────
	let editorOpen = $state(false);
	let isEdit = $state(false);
	let hasSecret = $state(false);
	let saving = $state(false);
	let form = $state({
		record_id: "",
		category: "llm",
		display_name: "",
		provider: "",
		model: "",
		base_url: "",
		username: "",
		secret: "",
		client_id: "",
		redirect_uri: "",
		api_version: "",
		login_customer_id: "",
		developer_token: "",
		client_secret: "",
		property: "",
	});

	let providers = $derived(providerMeta[form.category] ?? []);
	let providerOptions = $derived(providers.map((p) => ({ value: String(p.provider || ""), label: String(p.provider || "") })));
	let selectedMeta = $derived(providers.find((p) => p.provider === form.provider) ?? {});
	let requiresModel = $derived(["llm", "embedding", "reranker", "image"].includes(form.category));
	let supportsModels = $derived(requiresModel && selectedMeta.supports_model_listing !== false);
	let isPublisher = $derived(form.category === "publisher");
	let isGoogleAds = $derived(form.category === "google_ads");
	let isSearchConsole = $derived(form.category === "search_console");
	let showBaseUrl = $derived(
		!isGoogleAds && !isSearchConsole && form.provider !== "none" &&
			(["publisher", "vector_store", "serp"].includes(form.category) || requiresModel),
	);
	let showSecret = $derived(!isGoogleAds && !isSearchConsole && form.provider !== "none");
	let secretLabel = $derived(isPublisher ? "Application password" : form.category === "vector_store" ? "API key (optional)" : "API key");

	let modelOptions = $state<string[]>([]);

	function openCreate(category: string) {
		isEdit = false;
		hasSecret = false;
		modelOptions = [];
		const provider = providerDefaults[category] || "";
		form = {
			record_id: "", category, display_name: "",
			provider, model: "", base_url: "", username: "", secret: "",
			client_id: "", redirect_uri: "", api_version: "", login_customer_id: "",
			developer_token: "", client_secret: "", property: "",
		};
		applyProviderDefault();
		editorOpen = true;
	}

	function applyProviderDefault() {
		const meta = providerMeta[form.category]?.find((p) => p.provider === form.provider);
		if (meta?.default_base_url && !isEdit) form.base_url = String(meta.default_base_url);
		if (!requiresModel) form.model = "";
	}

	function onCategoryChange(value: string) {
		form.category = value;
		form.provider = providerDefaults[value] || "";
		form.model = "";
		form.base_url = "";
		modelOptions = [];
		applyProviderDefault();
	}

	function openEdit(i: Record<string, any>) {
		isEdit = true;
		hasSecret = Boolean(i.configuration?.masked);
		modelOptions = [];
		const cfg = i.configuration ?? {};
		form = {
			record_id: String(i.id || ""),
			category: String(i.category || ""),
			display_name: String(i.displayName || ""),
			provider: String(i.provider || ""),
			model: String(i.model || cfg.model || ""),
			base_url: String(cfg.base_url || ""),
			username: String(cfg.username || ""),
			secret: "",
			client_id: String(cfg.client_id || ""),
			redirect_uri: String(cfg.redirect_uri || ""),
			api_version: String(cfg.api_version || ""),
			login_customer_id: String(cfg.login_customer_id || ""),
			developer_token: "",
			client_secret: "",
			property: String(cfg.property || ""),
		};
		editorOpen = true;
	}

	async function fetchModels() {
		if (!form.record_id) return;
		const env = await getPartial(`/projects/${projectId}/integrations/${form.record_id}/models`);
		if (env.kind === "template" && Array.isArray(env.context?.models)) {
			modelOptions = env.context.models.map((m: any) => String(m));
			if (!modelOptions.length) toast.info("No models returned — enter the model ID manually.");
		} else {
			toast.error("Could not fetch models.");
		}
	}

	async function save(e: SubmitEvent) {
		e.preventDefault();
		if (saving) return;
		if (!form.display_name.trim()) {
			toast.error("Enter a display name.");
			return;
		}
		if (!form.provider) {
			toast.error("Pick a provider.");
			return;
		}
		saving = true;
		const env = await runAction(`/projects/${projectId}/integrations`, form);
		saving = false;
		if (isErrorEnvelope(env)) return;
		editorOpen = false;
		emitRefresh("refresh");
	}

	// ── Row actions ────────────────────────────────────────────────────
	let busyId = $state("");
	async function toggle(i: Record<string, any>) {
		await act(`/projects/${projectId}/integrations/${i.id}/toggle`, {});
	}
	async function remove(i: Record<string, any>) {
		const ok = await confirmDialog({ title: "Delete this integration?", description: "This cannot be undone.", confirmLabel: "Delete", destructive: true });
		if (!ok) return;
		await act(`/projects/${projectId}/integrations/${i.id}/delete`, {});
	}

	type TestResult = { ok: boolean; latency_ms?: number; models?: string[]; message?: string };
	let testResults = $state<Record<string, { loading: boolean; result: TestResult | null; health?: string }>>({});
	function healthOf(i: Record<string, any>): string {
		return String(testResults[i.id]?.health || i.healthStatus || "");
	}
	async function test(i: Record<string, any>) {
		const id = String(i.id);
		testResults = { ...testResults, [id]: { loading: true, result: null } };
		const env = await runAction(`/projects/${projectId}/integrations/${id}/test`, {});
		if (env.kind === "template") {
			const c = env.context ?? {};
			testResults = { ...testResults, [id]: { loading: false, result: c.result ?? null, health: String(c.integration?.healthStatus || "") } };
			emitRefresh("refresh");
		} else if (isErrorEnvelope(env)) {
			testResults = { ...testResults, [id]: { loading: false, result: null } };
		} else {
			testResults = { ...testResults, [id]: { loading: false, result: null } };
		}
	}
</script>

<div class="mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="text-xl font-bold tracking-[-0.02em]">Connections</h2>
		<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
			Providers this project uses — one connection per provider. Test, activate or edit them here; pick them in Settings and the other tabs.
		</p>
	</div>
	<Button size="sm" onclick={() => openCreate("llm")}>
		<Plus class="size-4" />
		Add connection
	</Button>
</div>

{#if groups.length}
	<div class="flex flex-col gap-4">
		{#each groups as group (group.category)}
			<section class="surface overflow-hidden">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<div class="flex items-center gap-2">
						<h3 class="mono-label text-muted-foreground">{group.label}</h3>
						<Badge variant="secondary" class="text-[0.65rem] tabular-nums">{group.items.length}</Badge>
					</div>
					<Button variant="ghost" size="sm" onclick={() => openCreate(group.category)}>
						<Plus class="size-3.5" />
						Add
					</Button>
				</div>
				<div class="overflow-x-auto">
					<table class="w-full text-sm">
						<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
							<tr>
								<th class="px-3 py-2 font-medium">Name</th>
								<th class="hidden px-3 py-2 font-medium xl:table-cell">Provider</th>
								<th class="hidden px-3 py-2 font-medium xl:table-cell">Key</th>
								<th class="px-3 py-2 font-medium">Health</th>
								<th class="hidden px-3 py-2 font-medium md:table-cell">Last test</th>
								<th class="px-3 py-2 font-medium">Active</th>
								<th class="px-3 py-2"><span class="sr-only">Actions</span></th>
							</tr>
						</thead>
						<tbody class="divide-y divide-border">
							{#each group.items as i (i.id)}
								{@const hs = healthOf(i)}
								<tr class="align-top transition-colors hover:bg-muted/30">
									<td class="max-w-32 truncate px-3 py-2.5 text-xs font-medium sm:max-w-none">{i.displayName}</td>
									<td class="hidden px-3 py-2.5 text-xs text-muted-foreground xl:table-cell" dir="ltr">{i.provider}</td>
									<td class="hidden px-3 py-2.5 font-mono text-xs text-muted-foreground xl:table-cell" dir="ltr">{i.configuration?.masked || "—"}</td>
									<td class="px-3 py-2.5">
										<Badge variant="secondary" class={hs === "healthy" ? "bg-success/12 text-success" : hs === "unhealthy" ? "bg-destructive/10 text-destructive" : hs === "degraded" ? "bg-warning/15 text-warning" : ""}>
											{healthLabels[hs] ?? (hs || "Unknown")}
										</Badge>
									</td>
									<td class="hidden whitespace-nowrap px-3 py-2.5 text-xs text-muted-foreground md:table-cell">
										{i.lastTestedAt ? locDt(i.lastTestedAt) : "—"}
									</td>
									<td class="px-3 py-2.5">
										<input
											type="checkbox"
											class="size-4 accent-primary"
											checked={Boolean(i.enabled)}
											onchange={() => toggle(i)}
											aria-label={`Toggle connection ${i.displayName}`}
										/>
									</td>
									<td class="whitespace-nowrap px-3 py-2.5">
										<div class="flex items-center justify-end gap-1">
											<Button variant="ghost" size="sm" onclick={() => openEdit(i)}>Edit</Button>
											<Button size="sm" onclick={() => test(i)} disabled={testResults[i.id]?.loading}>
												{#if testResults[i.id]?.loading}<LoaderCircle class="size-3.5 animate-spin" />{/if}
												Test
											</Button>
											<Button variant="ghost" size="sm" class="px-2 text-destructive hover:text-destructive" onclick={() => remove(i)} aria-label="Delete connection">
												<MoreHorizontal class="size-4" />
											</Button>
										</div>
									</td>
								</tr>
								{#if testResults[i.id]?.result}
									{@const r = testResults[i.id].result!}
									<tr>
										<td colspan="7" class="px-3 pb-2.5">
											<div class={`flex flex-wrap items-center gap-2 rounded-[10px] border px-3 py-2 text-xs ${r.ok ? "border-success/40 bg-success/5" : "border-destructive/40 bg-destructive/5"}`}>
												<Badge variant="secondary" class={r.ok ? "bg-success/12 text-success" : "bg-destructive/10 text-destructive"}>
													{#if r.ok}<CheckCircle2 class="mr-1 size-3.5" />{:else}<CircleAlert class="mr-1 size-3.5" />{/if}
													{r.ok ? "Succeeded" : "Failed"}
												</Badge>
												{#if r.latency_ms !== undefined}<span class="text-muted-foreground">Latency: {r.latency_ms}ms</span>{/if}
												{#if r.models?.length}
													<span class="text-muted-foreground">Available models: {r.models.length} — {r.models.slice(0, 5).join(", ")}{r.models.length > 5 ? "…" : ""}</span>
												{:else if r.ok && i.category === "llm"}
													<span class="text-muted-foreground">Model listing is not supported by this provider — enter the model ID manually.</span>
												{:else if r.ok && i.category === "embedding"}
													<span class="text-muted-foreground">Connection OK — set the embedding model under “Project settings → Text embedding”.</span>
												{:else if r.ok}
													<span class="text-muted-foreground">Connection OK.</span>
												{/if}
												{#if !r.ok && r.message}<span class="break-all font-mono text-destructive" dir="ltr">{r.message}</span>{/if}
											</div>
										</td>
									</tr>
								{/if}
							{/each}
						</tbody>
					</table>
				</div>
			</section>
		{/each}
	</div>
{:else}
	<section class="surface">
		<div class="flex flex-col items-center justify-center gap-3 px-5 py-10 text-center">
			<p class="font-bold text-foreground/80">No connections yet</p>
			<p class="text-sm text-muted-foreground">Add a connection to use an LLM, embeddings, a vector store, WordPress, images, SERP or Google Ads.</p>
			<Button size="sm" onclick={() => openCreate("llm")}>Add your first connection</Button>
		</div>
	</section>
{/if}

<!-- Add/edit modal -->
<Modal
	bind:open={editorOpen}
	title={isEdit ? "Edit connection" : "New connection"}
	description={isEdit ? "Secrets are encrypted at rest — leave a secret blank to keep the existing one." : "Connect a provider for this website."}
>
	<form class="flex flex-col gap-4" onsubmit={save}>
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			{#if !isEdit}
				<div>
					<Label for="int-category">Category *</Label>
					<div class="mt-1.5">
						<SelectField id="int-category" value={form.category} options={categoryOptions} onchange={onCategoryChange} />
					</div>
				</div>
			{:else}
				<div>
					<Label for="int-category-disabled">Category</Label>
					<Input id="int-category-disabled" class="mt-1.5" value={categories[form.category] ?? form.category} disabled />
				</div>
			{/if}
			<div>
				<Label for="int-name">Display name *</Label>
				<Input id="int-name" class="mt-1.5" placeholder="e.g. Main OpenAI" bind:value={form.display_name} required />
			</div>
		</div>

		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<div>
				<Label>Provider *</Label>
				<div class="mt-1.5">
					<SelectField value={form.provider} options={providerOptions} onchange={(v) => { form.provider = v; applyProviderDefault(); }} />
				</div>
				<span class="mt-1 block text-xs leading-relaxed text-muted-foreground">{selectedMeta.description ?? ""}</span>
			</div>
			{#if requiresModel}
				<div>
					<Label for="int-model">Model *</Label>
					<div class="mt-1.5 flex gap-2">
						<Input id="int-model" class="flex-1" dir="ltr" placeholder="Provider model ID" list="int-models" bind:value={form.model} required={requiresModel} />
						{#if isEdit && supportsModels}
							<Button type="button" variant="ghost" size="sm" onclick={fetchModels} disabled={!form.record_id}>
								<RefreshCw class="size-3.5" />
								Fetch
							</Button>
						{/if}
					</div>
					<datalist id="int-models">
						{#each modelOptions as m (m)}<option value={m}></option>{/each}
					</datalist>
					<span class="mt-1 block text-xs text-muted-foreground">
						{isEdit && supportsModels
							? "Fetched from the saved connection — you can also type the model ID."
							: "Save first to fetch models, or type the model ID now."}
					</span>
				</div>
			{/if}
		</div>

		{#if showBaseUrl}
			<div>
				<Label for="int-base">Base URL</Label>
				<Input id="int-base" class="mt-1.5" dir="ltr" placeholder={selectedMeta.default_base_url || "https://api.example.com/v1"} bind:value={form.base_url} />
			</div>
		{/if}

		{#if isPublisher}
			<div>
				<Label for="int-user">WordPress username</Label>
				<Input id="int-user" class="mt-1.5" dir="ltr" autocomplete="off" bind:value={form.username} />
			</div>
		{/if}

		{#if isGoogleAds}
			<div class="flex flex-col gap-3">
				<div><Label>Google Ads client ID</Label><Input class="mt-1.5" dir="ltr" placeholder="1234.apps.googleusercontent.com" bind:value={form.client_id} /></div>
				<div><Label>Redirect URI</Label><Input class="mt-1.5" dir="ltr" placeholder="https://your-app/auth/google-ads/callback" bind:value={form.redirect_uri} /></div>
				<div><Label>API version (optional)</Label><Input class="mt-1.5" dir="ltr" placeholder="v25" bind:value={form.api_version} /></div>
				<div><Label>Login customer ID (optional)</Label><Input class="mt-1.5" dir="ltr" placeholder="1234567890" bind:value={form.login_customer_id} /></div>
				<div><Label>Developer token (optional)</Label><Input type="password" class="mt-1.5" dir="ltr" autocomplete="new-password" bind:value={form.developer_token} /></div>
				<div>
					<Label>Client secret</Label>
					<Input type="password" class="mt-1.5" dir="ltr" autocomplete="new-password" placeholder="If left empty, the previous value is kept" bind:value={form.client_secret} />
				</div>
			</div>
		{/if}

		{#if isSearchConsole}
			<div class="flex flex-col gap-3">
				<div>
					<Label>Search Console property</Label>
					<Input class="mt-1.5" dir="ltr" placeholder="https://example.com/ or sc-domain:example.com" bind:value={form.property} />
					<span class="mt-1 block text-xs leading-relaxed text-muted-foreground">Use the exact property string from Search Console. You can also pick it after connecting on the Opportunities tab.</span>
				</div>
				<div><Label>Google OAuth client ID</Label><Input class="mt-1.5" dir="ltr" placeholder="1234.apps.googleusercontent.com" bind:value={form.client_id} /></div>
				<div>
					<Label>Redirect URI</Label>
					<Input class="mt-1.5" dir="ltr" placeholder="https://your-app/integrations/search-console/callback" bind:value={form.redirect_uri} />
					<span class="mt-1 block text-xs text-muted-foreground">Register it exactly at Google. Leave blank to use /integrations/search-console/callback on this domain.</span>
				</div>
				<div>
					<Label>Client secret</Label>
					<Input type="password" class="mt-1.5" dir="ltr" autocomplete="new-password" placeholder="If left empty, the previous value is kept" bind:value={form.client_secret} />
				</div>
			</div>
		{/if}

		{#if showSecret}
			<div>
				<Label for="int-secret">{secretLabel}</Label>
				<Input
					id="int-secret"
					type="password"
					class="mt-1.5"
					dir="ltr"
					autocomplete="new-password"
					placeholder={isEdit && hasSecret ? "Leave empty to keep the existing key" : ""}
					bind:value={form.secret}
				/>
				<span class="mt-1 block text-xs text-muted-foreground">
					When editing, leave empty to keep the existing key. The key is never stored or displayed in plaintext — only an encrypted version is kept.
				</span>
			</div>
		{/if}

		<div class="flex gap-3 pt-2">
			<Button type="submit" class="flex-1" disabled={saving}>
				{#if saving}<LoaderCircle class="size-4 animate-spin" />{/if}
				Save
			</Button>
			<Button type="button" variant="outline" class="flex-1" onclick={() => (editorOpen = false)}>Cancel</Button>
		</div>
	</form>
</Modal>

<!-- Parasite publishing accounts -->
<section class="surface mt-6 overflow-hidden">
	<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<div class="min-w-0">
			<h2 class="text-sm font-semibold">Parasite publishing accounts</h2>
			<p class="mt-0.5 text-xs text-muted-foreground">Off-site accounts Parasite posts through. Secrets are encrypted and never shown again.</p>
		</div>
		<Button variant="ghost" size="sm" href={`/projects/${projectId}?tab=distribution`}>Manage in Parasite</Button>
	</div>
	{#if parasiteConnections.length}
		<ul class="divide-y divide-border">
			{#each parasiteConnections as conn (conn.id)}
				<li class="flex flex-wrap items-center gap-2 px-5 py-3 text-sm">
					<span class="min-w-0 flex-1 truncate font-medium">{conn.name}</span>
					<Badge variant="secondary" class="text-[0.65rem]">{conn.platform}</Badge>
					<StatusBadge status={conn.health} class="text-[0.65rem]" />
					{#if !conn.enabled}<Badge variant="secondary" class="bg-warning/15 text-warning text-[0.65rem]">Disabled</Badge>{/if}
					{#if conn.accountName}<span class="text-xs text-muted-foreground">{conn.accountName}</span>{/if}
					<Button variant="ghost" size="sm" href={`/projects/${projectId}?tab=distribution`}>Open</Button>
				</li>
			{/each}
		</ul>
	{:else}
		<p class="px-5 py-4 text-xs text-muted-foreground">No publishing accounts yet. Add one in the Parasite tab; pieces stay prepared drafts without one.</p>
	{/if}
</section>
