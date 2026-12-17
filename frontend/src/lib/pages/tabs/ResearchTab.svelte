<script lang="ts">
	import { onDestroy } from "svelte";
	import {
		ChevronDown,
		RefreshCw,
		Link2,
		Upload,
		Search,
		Play,
		CircleAlert,
		CheckCircle2,
		ExternalLink,
	} from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Label } from "$lib/components/ui/label";
	import { Textarea } from "$lib/components/ui/textarea";
	import { Switch } from "$lib/components/ui/switch";
	import { Badge } from "$lib/components/ui/badge";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import Modal from "$lib/components/app/Modal.svelte";
	import { act, runAction, isErrorEnvelope } from "$lib/api";
	import { navigate } from "$lib/router.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { emitRefresh } from "$lib/store.svelte";
	import { listOf, locDt, locInt, toOptions } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	const STEPS = [
		{ key: "harvest", label: "Start with what you know", hint: "Recommended" },
		{ key: "import", label: "Already have a keyword list?", hint: "Upload it here" },
		{ key: "ads", label: "Connect Google for more detailed search data", hint: "Optional" },
		{ key: "run", label: "Tell us about your goals", hint: "" },
	] as const;

	let open = $state<Record<string, boolean>>({ harvest: true, import: false, ads: false, run: false });

	let connections = $derived(listOf<Record<string, any>>(ctx.connections));
	let customers = $derived(listOf<Record<string, any>>(ctx.customers));
	let runs = $derived(listOf<Record<string, any>>(ctx.runs));
	let countries = $derived(toOptions(ctx.countries));
	let languages = $derived(toOptions(ctx.languages));
	let googleAdsConfigured = $derived(Boolean(ctx.google_ads_configured));
	let serpConfigured = $derived(Boolean(ctx.serp_configured));
	let ga = $derived(String(ctx.ga || ""));

	const CLUSTERING = [
		{ value: "auto", label: "Automatic (recommended)" },
		{ value: "deterministic", label: "Deterministic (free)" },
		{ value: "embedding", label: "Existing embeddings" },
		{ value: "llm", label: "AI assisted" },
	];
	const NETWORKS = [
		{ value: "GOOGLE_SEARCH", label: "Google Search" },
		{ value: "GOOGLE_SEARCH_AND_PARTNERS", label: "Search + partners" },
	];

	// ── Harvest ────────────────────────────────────────────────────────
	let harvest = $state({ name: "", seeds: "", goal: "", country: "US", language: "en", clustering: "auto", max_keywords: "" });
	let harvestBusy = $state(false);

	async function submitHarvest(e: SubmitEvent) {
		e.preventDefault();
		if (harvestBusy) return;
		if (!harvest.seeds.trim()) {
			toast.error("Add at least one seed keyword.");
			return;
		}
		harvestBusy = true;
		const env = await runAction(`/projects/${projectId}/research/harvest`, harvest);
		harvestBusy = false;
		if (env.kind === "redirect" && env.location) {
			navigate(env.location);
			return;
		}
		if (isErrorEnvelope(env)) return;
		emitRefresh("refresh");
	}

	// ── Import ─────────────────────────────────────────────────────────
	let imp = $state({
		name: "",
		keywords: "",
		site: "",
		competitors: "",
		goal: "",
		country: "US",
		language: "en",
		network: "GOOGLE_SEARCH",
		clustering: "auto",
		force: false,
	});
	let impFile = $state<File | null>(null);
	let impBusy = $state(false);
	let preview = $state<Record<string, any> | null>(null);

	async function submitImport(e: SubmitEvent) {
		e.preventDefault();
		if (impBusy) return;
		if (!impFile) {
			toast.error("Choose a Keyword Planner file to upload.");
			return;
		}
		impBusy = true;
		const fd = new FormData();
		fd.append("file", impFile);
		for (const [k, v] of Object.entries(imp)) {
			if (typeof v === "boolean") {
				if (v) fd.append(k, "1");
			} else fd.append(k, v);
		}
		const env = await runAction(`/projects/${projectId}/research/import`, fd);
		impBusy = false;
		if (env.kind === "redirect" && env.location) {
			navigate(env.location);
			return;
		}
		if (isErrorEnvelope(env)) return;
		emitRefresh("refresh");
	}

	async function previewFile() {
		if (!impFile) {
			toast.error("Choose a Keyword Planner file first.");
			return;
		}
		impBusy = true;
		const fd = new FormData();
		fd.append("file", impFile);
		const env = await runAction(`/projects/${projectId}/research/import/preview`, fd);
		impBusy = false;
		if (env.kind === "template") preview = env.context ?? {};
		else if (isErrorEnvelope(env)) return;
	}

	// ── Google Ads ─────────────────────────────────────────────────────
	let adsBusy = $state(false);
	async function discover() {
		adsBusy = true;
		await act(`/projects/${projectId}/google-ads/customers/discover`, {});
		adsBusy = false;
	}
	async function disconnect() {
		const ok = await confirmDialog({ title: "Disconnect this Google Ads account?", confirmLabel: "Disconnect", destructive: true });
		if (!ok) return;
		await act(`/projects/${projectId}/google-ads/disconnect`, {});
	}
	async function selectCustomer(c: Record<string, any>) {
		await act(`/projects/${projectId}/google-ads/customers/select`, { customer_record_id: c.id });
	}

	// ── Run ────────────────────────────────────────────────────────────
	let run = $state({
		name: "",
		keywords: "",
		site: "",
		urls: "",
		competitors: "",
		goal: "",
		country: "US",
		language: "en",
		network: "GOOGLE_SEARCH",
		clustering: "auto",
		max_keywords: "",
		max_competitor_pages: "",
		max_serp_queries: "",
		include_adult: false,
		refresh: false,
		customer_id: "",
		connection_id: "",
	});
	let runBusy = $state(false);
	let moreOptions = $state(false);

	$effect(() => {
		const firstCustomer = customers[0];
		if (firstCustomer && !run.customer_id) run.customer_id = String(firstCustomer.customerId || "");
		const firstConn = connections[0];
		if (firstConn) run.connection_id = String(firstConn.id || "");
	});

	let customerOptions = $derived(
		customers.map((c) => ({
			value: String(c.customerId || ""),
			label: `${c.descriptiveName || c.customerId} · ${c.customerId}`,
		})),
	);

	async function submitRun(e: SubmitEvent) {
		e.preventDefault();
		if (runBusy) return;
		runBusy = true;
		const payload: Record<string, any> = { ...run };
		if (!customers.length) delete payload.customer_id;
		const env = await runAction(`/projects/${projectId}/research/start`, payload);
		runBusy = false;
		if (env.kind === "redirect" && env.location) {
			navigate(env.location);
			return;
		}
		if (env.kind === "events" && env.redirect) {
			navigate(env.redirect);
			return;
		}
		if (isErrorEnvelope(env)) return;
		emitRefresh("refresh");
	}

	// ── Inline link helper (config link is a client-side tab switch) ──
	function goIntegrations() {
		navigate(`/projects/${projectId}?tab=integrations`);
	}

	function gaMessage(): string {
		switch (ga) {
			case "connected":
				return "Google Ads connected.";
			case "unconfigured":
				return "Google Ads OAuth is not configured for this project yet.";
			case "denied":
				return "Google Ads access was denied.";
			case "error":
				return "Google Ads connection failed. Try again.";
			default:
				return "";
		}
	}
</script>

<div class="mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="text-xl font-bold tracking-[-0.02em]">Find content opportunities</h2>
		<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
			Tell us what your website is about. We will look for useful topics people search for and turn them into a practical content plan.
		</p>
	</div>
	<a class="btn-like inline-flex items-center gap-1.5 rounded-[10px] px-2.5 py-1.5 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground" href="/help/SEO_RESEARCH.md" target="_blank" rel="noopener">
		How this works
		<ExternalLink class="size-3.5" />
	</a>
</div>

<div class="flex flex-col gap-4">
	{#if ga}
		<div class={`flex items-start gap-2 rounded-xl border px-4 py-3 text-sm ${ga === "connected" ? "border-success/25 bg-success/5 text-success" : "border-warning/30 bg-warning/5 text-warning"}`}>
			{#if ga === "connected"}<CheckCircle2 class="mt-0.5 size-4 shrink-0" />{:else}<CircleAlert class="mt-0.5 size-4 shrink-0" />{/if}
			<span>{gaMessage()}</span>
		</div>
	{/if}

	<!-- Harvest -->
	<section class="surface overflow-hidden">
		<button type="button" class="flex w-full items-center gap-2 px-5 py-3.5 text-left" onclick={() => (open.harvest = !open.harvest)} aria-expanded={open.harvest}>
			<h3 class="font-semibold">Start with what you already know</h3>
			<span class="text-xs text-muted-foreground">Recommended</span>
			<ChevronDown class={`ms-auto size-4 shrink-0 text-muted-foreground transition-transform ${open.harvest ? "rotate-180" : ""}`} />
		</button>
		{#if open.harvest}
			<div class="border-t border-border p-5">
				<p class="mb-3 text-sm leading-relaxed text-muted-foreground">
					Free, and no Google Ads account needed: your seeds are expanded through public autocomplete — the queries people actually type into Google, YouTube, Bing, DuckDuckGo and Amazon — then clustered and turned into article opportunities.
				</p>
				<p class="mb-4 text-sm leading-relaxed text-muted-foreground">
					A keyword only carries a search volume here if this project already collected one (an earlier Keyword Planner export or research run); everything else is left unmeasured rather than estimated.
				</p>
				<form class="grid grid-cols-1 gap-4 md:grid-cols-2" onsubmit={submitHarvest}>
					<div class="md:col-span-2">
						<Label for="harvest-name">Run name</Label>
						<Input id="harvest-name" class="mt-1.5" placeholder="e.g. Gym software — harvested US" bind:value={harvest.name} />
					</div>
					<div class="md:col-span-2">
						<Label for="harvest-seeds">Seed keywords</Label>
						<Textarea
							id="harvest-seeds"
							class="mt-1.5 min-h-32 font-mono text-[0.8125rem]"
							rows={6}
							placeholder={"gym management software\ngym member retention\npersonal trainer business\nMindbody"}
							bind:value={harvest.seeds}
						/>
						<p class="mt-1.5 text-xs leading-relaxed text-muted-foreground">One per line. Seeds in different topics beat seeds that reword each other — synonyms reopen the same question space.</p>
					</div>
					<div class="md:col-span-2">
						<Label for="harvest-goal">Research goal</Label>
						<Textarea id="harvest-goal" class="mt-1.5" rows={3} placeholder="Get qualified US traffic from gym owners and drive demo requests." bind:value={harvest.goal} />
					</div>
					<div>
						<Label>Country</Label>
						<div class="mt-1.5"><SelectField value={harvest.country} options={countries} onchange={(v) => (harvest.country = v)} /></div>
					</div>
					<div>
						<Label>Language</Label>
						<div class="mt-1.5"><SelectField value={harvest.language} options={languages} onchange={(v) => (harvest.language = v)} /></div>
					</div>
					<div>
						<Label>Clustering</Label>
						<div class="mt-1.5"><SelectField value={harvest.clustering} options={CLUSTERING} onchange={(v) => (harvest.clustering = v)} /></div>
					</div>
					<div>
						<Label for="harvest-max">Maximum keywords</Label>
						<Input id="harvest-max" class="mt-1.5" type="number" min="0" placeholder="600" bind:value={harvest.max_keywords} />
						<p class="mt-1.5 text-xs leading-relaxed text-muted-foreground">0 = no limit. Each keyword costs a little model time later, so a cap keeps a run sane.</p>
					</div>
					<div class="flex flex-wrap items-center gap-3 md:col-span-2">
						<Button type="submit" size="sm" disabled={harvestBusy}>
							{#if harvestBusy}<span class="size-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"></span>{/if}
							Harvest and build the roadmap
						</Button>
						<span class="text-xs text-muted-foreground">Runs in the background — you can leave this page.</span>
					</div>
				</form>
			</div>
		{/if}
	</section>

	<!-- Import -->
	<section class="surface overflow-hidden">
		<button type="button" class="flex w-full items-center gap-2 px-5 py-3.5 text-left" onclick={() => (open.import = !open.import)} aria-expanded={open.import}>
			<h3 class="font-semibold">Already have a keyword list?</h3>
			<span class="text-xs text-muted-foreground">Upload it here</span>
			<ChevronDown class={`ms-auto size-4 shrink-0 text-muted-foreground transition-transform ${open.import ? "rotate-180" : ""}`} />
		</button>
		{#if open.import}
			<div class="border-t border-border p-5">
				<p class="mb-3 text-sm leading-relaxed text-muted-foreground">
					This is the simplest way to start. No Google Ads API access is required — upload a Keyword Planner export, then we will classify and cluster it.
				</p>
				<p class="mb-4 text-sm leading-relaxed text-muted-foreground">
					The Google metrics are kept exactly as they are; AI classifies intent, clusters keywords and proposes article opportunities — like the API path.
				</p>
				<form class="grid grid-cols-1 gap-4 md:grid-cols-2" onsubmit={submitImport}>
					<div class="md:col-span-2">
						<Label for="imp-name">Research name</Label>
						<Input id="imp-name" class="mt-1.5" placeholder="e.g. Gym software — US" bind:value={imp.name} />
					</div>
					<div class="md:col-span-2">
						<Label for="imp-file">Keyword Planner file (CSV or XLSX)</Label>
						<div class="mt-1.5 flex flex-wrap items-center gap-2">
							<Input
								id="imp-file"
								type="file"
								accept=".csv,.xlsx,.xlsm"
								class="max-w-sm"
								onchange={(e) => {
									impFile = (e.currentTarget as HTMLInputElement).files?.[0] ?? null;
									preview = null;
								}}
							/>
							<Button type="button" variant="outline" size="sm" onclick={previewFile} disabled={!impFile || impBusy}>Preview columns</Button>
						</div>
						<p class="mt-1.5 text-xs text-muted-foreground">Up to 20 MB. Columns are detected automatically.</p>
					</div>

					{#if preview}
						<div class="md:col-span-2 rounded-[10px] border border-border bg-muted/40 p-4">
							<div class={`mb-3 rounded-[8px] px-3 py-2 text-xs ${preview.report?.ok ? "bg-success/10 text-success" : "bg-warning/10 text-warning"}`}>
								{#if preview.report?.ok}
									Detected {preview.report.ideas} keyword(s) in <span class="font-mono">{preview.file_name}</span> ({listOf<string>(preview.detected).join(", ")}).
								{:else}
									Could not detect a keyword column in <span class="font-mono">{preview.file_name}</span>.
								{/if}
							</div>
							<div class="mb-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
								<div><span class="text-muted-foreground">Format</span><div class="font-medium">{preview.report?.format ?? "—"}</div></div>
								<div><span class="text-muted-foreground">Keywords</span><div class="font-medium tabular-nums">{locInt(preview.report?.ideas)}</div></div>
								<div><span class="text-muted-foreground">Skipped</span><div class="font-medium tabular-nums">{locInt(preview.report?.skipped)}</div></div>
								<div><span class="text-muted-foreground">Columns</span><div class="font-medium">{Object.keys(preview.report?.columns ?? {}).length}</div></div>
							</div>
							{#if listOf<Record<string, any>>(preview.ideas).length}
								<div class="overflow-x-auto rounded-[8px] border border-border bg-card">
									<table class="w-full text-xs">
										<thead class="border-b border-border text-left text-muted-foreground">
											<tr><th class="px-3 py-1.5 font-medium">Keyword</th><th class="px-3 py-1.5 font-medium">Searches</th><th class="px-3 py-1.5 font-medium">Paid comp.</th><th class="px-3 py-1.5 font-medium">Index</th><th class="px-3 py-1.5 font-medium">Avg CPC</th></tr>
										</thead>
										<tbody class="divide-y divide-border">
											{#each listOf<Record<string, any>>(preview.ideas).slice(0, 20) as idea, i (i)}
												<tr>
													<td class="px-3 py-1.5">{idea.text}</td>
													<td class="px-3 py-1.5 tabular-nums">{locInt(idea.avg_monthly_searches)}</td>
													<td class="px-3 py-1.5">{idea.competition ?? "—"}</td>
													<td class="px-3 py-1.5 tabular-nums">{idea.competition_index ?? "—"}</td>
													<td class="px-3 py-1.5 tabular-nums">{idea.average_cpc_micros != null ? (Number(idea.average_cpc_micros) / 1e6).toFixed(2) : "—"} {idea.currency_code ?? ""}</td>
												</tr>
											{/each}
										</tbody>
									</table>
								</div>
								{#if listOf(preview.ideas).length > 20}
									<p class="mt-1.5 text-xs text-muted-foreground">Showing the first 20 of {listOf(preview.ideas).length} keywords.</p>
								{/if}
							{/if}
						</div>
					{/if}

					<div>
						<Label for="imp-keywords">Seed keywords (optional)</Label>
						<Textarea id="imp-keywords" class="mt-1.5" rows={3} bind:value={imp.keywords} />
						<p class="mt-1.5 text-xs text-muted-foreground">One per line — context for the AI, not for metrics.</p>
					</div>
					<div>
						<Label for="imp-site">Your site (optional)</Label>
						<Input id="imp-site" class="mt-1.5" placeholder="https://example.com" bind:value={imp.site} />
					</div>
					<div>
						<Label for="imp-competitors">Competitors (optional)</Label>
						<Textarea id="imp-competitors" class="mt-1.5" rows={2} bind:value={imp.competitors} />
						<p class="mt-1.5 text-xs text-muted-foreground">One domain per line.</p>
					</div>
					<div>
						<Label for="imp-goal">Research goal</Label>
						<Textarea id="imp-goal" class="mt-1.5" rows={3} placeholder="What do you want this research to achieve?" bind:value={imp.goal} />
					</div>
					<div><Label>Country</Label><div class="mt-1.5"><SelectField value={imp.country} options={countries} onchange={(v) => (imp.country = v)} /></div></div>
					<div><Label>Language</Label><div class="mt-1.5"><SelectField value={imp.language} options={languages} onchange={(v) => (imp.language = v)} /></div></div>
					<div><Label>Network</Label><div class="mt-1.5"><SelectField value={imp.network} options={NETWORKS} onchange={(v) => (imp.network = v)} /></div></div>
					<div><Label>Clustering</Label><div class="mt-1.5"><SelectField value={imp.clustering} options={CLUSTERING} onchange={(v) => (imp.clustering = v)} /></div></div>
					<label class="flex items-center gap-2.5 text-sm md:col-span-2">
						<input type="checkbox" class="size-4 accent-primary" bind:checked={imp.force} />
						Re-analyse even if an identical run exists
					</label>
					<div class="flex flex-wrap items-center gap-3 md:col-span-2">
						<Button type="submit" size="sm" disabled={impBusy || !impFile}>
							{#if impBusy}<span class="size-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"></span>{/if}
							Analyse imported keywords
						</Button>
						<span class="text-xs text-muted-foreground">You can review the detected columns before starting.</span>
					</div>
				</form>
			</div>
		{/if}
	</section>

	<!-- Google Ads -->
	<section class="surface overflow-hidden">
		<button type="button" class="flex w-full items-center gap-2 px-5 py-3.5 text-left" onclick={() => (open.ads = !open.ads)} aria-expanded={open.ads}>
			<h3 class="font-semibold">Connect Google for more detailed search data</h3>
			{#if connections.length}
				<Badge variant="secondary" class="bg-success/12 text-success">Connected</Badge>
			{:else if googleAdsConfigured}
				<Badge variant="secondary" class="bg-warning/15 text-warning">Not connected</Badge>
			{:else}
				<Badge variant="secondary">Optional</Badge>
			{/if}
			<ChevronDown class={`ms-auto size-4 shrink-0 text-muted-foreground transition-transform ${open.ads ? "rotate-180" : ""}`} />
		</button>
		{#if open.ads}
			<div class="flex flex-col gap-4 border-t border-border p-5">
				<p class="text-xs leading-relaxed text-muted-foreground">
					Keyword research needs a Google Ads OAuth client for this project.
					{#if !googleAdsConfigured}
						Add it under <button type="button" class="font-semibold text-foreground underline-offset-2 hover:underline" onclick={goIntegrations}>Connections → Google Ads</button> (client ID, redirect URI, client secret), then connect below. Competitor and site research works without it.
					{/if}
				</p>

				{#if connections.length}
					<div class="overflow-x-auto rounded-[10px] border border-border">
						<table class="w-full text-sm">
							<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
								<tr><th class="px-3 py-2 font-medium">Google account</th><th class="px-3 py-2 font-medium">Status</th><th class="hidden px-3 py-2 font-medium sm:table-cell">Last verified</th><th class="px-3 py-2"></th></tr>
							</thead>
							<tbody class="divide-y divide-border">
								{#each connections as c (c.id)}
									<tr>
										<td class="px-3 py-2">
											{c.email || c.googleAccountId || "Google Ads account"}
											{#if c.displayName}<span class="block text-xs text-muted-foreground">{c.displayName}</span>{/if}
										</td>
										<td class="px-3 py-2"><StatusBadge status={c.status} /></td>
										<td class="hidden px-3 py-2 text-xs text-muted-foreground sm:table-cell">{c.lastVerifiedAt ? locDt(c.lastVerifiedAt) : "—"}</td>
										<td class="px-3 py-2 text-end whitespace-nowrap">
											<Button variant="ghost" size="sm" onclick={discover} disabled={adsBusy}>
												<RefreshCw class={`size-3.5 ${adsBusy ? "animate-spin" : ""}`} />
												Refresh accounts
											</Button>
											<Button variant="ghost" size="sm" class="text-destructive hover:text-destructive" onclick={disconnect}>Disconnect</Button>
										</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>

					{#if customers.length}
						<div class="border-t border-border pt-3">
							<p class="mono-label mb-2 text-muted-foreground">Accounts</p>
							<div class="overflow-x-auto rounded-[10px] border border-border">
								<table class="w-full text-sm">
									<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
										<tr><th class="px-3 py-2 font-medium">Account</th><th class="px-3 py-2 font-medium">Customer ID</th><th class="hidden px-3 py-2 font-medium sm:table-cell">Currency</th><th class="hidden px-3 py-2 font-medium md:table-cell">Time zone</th><th class="px-3 py-2"></th></tr>
									</thead>
									<tbody class="divide-y divide-border">
										{#each customers as c (c.id)}
											<tr>
												<td class="px-3 py-2">
													{c.descriptiveName || c.customerId}
													{#if c.isManager}<Badge variant="secondary" class="ms-1.5 text-[0.65rem]">Manager</Badge>{/if}
												</td>
												<td class="px-3 py-2 font-mono text-xs text-muted-foreground">{c.customerId}</td>
												<td class="hidden px-3 py-2 text-xs text-muted-foreground sm:table-cell">{c.currencyCode || "—"}</td>
												<td class="hidden px-3 py-2 text-xs text-muted-foreground md:table-cell">{c.timeZone || "—"}</td>
												<td class="px-3 py-2 text-end">
													<Button size="sm" onclick={() => selectCustomer(c)}>Use for research</Button>
												</td>
											</tr>
										{/each}
									</tbody>
								</table>
							</div>
						</div>
					{:else}
						<Empty compact title="No accounts yet" hint="No accessible Google Ads customers were returned. Check the connection, then Refresh accounts." />
					{/if}
				{:else if googleAdsConfigured}
					<Empty
						compact
						title="No Google Ads connection"
						hint="Connect an account to pull keyword ideas, search demand, competition and CPC."
					>
						<a class="inline-flex h-9 items-center rounded-[10px] bg-primary px-3 text-sm font-medium text-primary-foreground" href={`/projects/google-ads/connect?project_id=${projectId}`}>Connect Google Ads</a>
					</Empty>
				{:else}
					<Empty compact title="Google Ads is not set up" hint="Until then, research still runs on site and competitor seeds.">
						<Button size="sm" onclick={goIntegrations}>Configure Google Ads</Button>
					</Empty>
				{/if}
			</div>
		{/if}
	</section>

	<!-- Run research -->
	<section class="surface overflow-hidden">
		<button type="button" class="flex w-full items-center gap-2 px-5 py-3.5 text-left" onclick={() => (open.run = !open.run)} aria-expanded={open.run}>
			<h3 class="font-semibold">Tell us about your goals</h3>
			{#if !serpConfigured}<span class="text-xs text-muted-foreground">SERP not configured — Google Ads + site intelligence mode</span>{/if}
			<ChevronDown class={`ms-auto size-4 shrink-0 text-muted-foreground transition-transform ${open.run ? "rotate-180" : ""}`} />
		</button>
		{#if open.run}
			<form class="flex flex-col gap-5 border-t border-border p-5" onsubmit={submitRun}>
				<p class="text-sm text-muted-foreground">Use any combination of these. You do not need to understand SEO terms.</p>
				<div class="grid gap-4 md:grid-cols-2">
					<div class="md:col-span-2">
						<Label for="run-name">Name this plan</Label>
						<Input id="run-name" class="mt-1.5" placeholder="Ideas for my gardening shop" bind:value={run.name} />
						<p class="mt-1.5 text-xs text-muted-foreground">Optional. This helps you find it later.</p>
					</div>
					<div class="md:col-span-2">
						<Label for="run-keywords">What do people search for?</Label>
						<Textarea id="run-keywords" class="mt-1.5 font-mono text-[0.8125rem]" rows={4} placeholder={"organic gardening\nvegetable garden ideas\ncomposting for beginners"} bind:value={run.keywords} />
						<p class="mt-1.5 text-xs text-muted-foreground">One idea per line. Use everyday words.</p>
					</div>
					<div>
						<Label for="run-site">Your website address</Label>
						<Input id="run-site" class="mt-1.5" placeholder="https://example.com" bind:value={run.site} />
						<p class="mt-1.5 text-xs text-muted-foreground">We can learn from the pages you already have.</p>
					</div>
					<div>
						<Label for="run-urls">Important pages</Label>
						<Textarea id="run-urls" class="mt-1.5" rows={2} placeholder="https://example.com/products" bind:value={run.urls} />
						<p class="mt-1.5 text-xs text-muted-foreground">Optional. One page per line.</p>
					</div>
					<div class="md:col-span-2">
						<Label for="run-competitors">Similar websites</Label>
						<Textarea id="run-competitors" class="mt-1.5" rows={2} placeholder={"example.com\nanother-example.com"} bind:value={run.competitors} />
						<p class="mt-1.5 text-xs text-muted-foreground">Optional. We use these to spot useful gaps.</p>
					</div>
				</div>

				{#if customers.length}
					<div>
						<Label>Google Ads account</Label>
						<div class="mt-1.5">
							<SelectField value={run.customer_id} options={customerOptions} onchange={(v) => (run.customer_id = v)} />
						</div>
						<p class="mt-1.5 text-xs text-muted-foreground">Keyword research is billed to this account.</p>
					</div>
				{/if}

				<div>
					<Label for="run-goal">What would success look like?</Label>
					<Textarea id="run-goal" class="mt-1.5" rows={3} placeholder="Bring more people to my shop and help them choose the right products." bind:value={run.goal} />
					<p class="mt-1.5 text-xs text-muted-foreground">Write this in your own words. It helps us suggest better ideas.</p>
				</div>

				<div class="border-t border-border pt-3">
					<button type="button" class="text-xs font-medium text-muted-foreground hover:text-foreground" onclick={() => (moreOptions = !moreOptions)}>
						{moreOptions ? "Hide" : "More"} options
					</button>
					{#if moreOptions}
						<div class="mt-4 flex flex-col gap-5">
							<div class="grid gap-4 md:grid-cols-2">
								<div><Label>Country</Label><div class="mt-1.5"><SelectField value={run.country} options={countries} onchange={(v) => (run.country = v)} /></div></div>
								<div><Label>Language</Label><div class="mt-1.5"><SelectField value={run.language} options={languages} onchange={(v) => (run.language = v)} /></div></div>
								<div><Label>Network</Label><div class="mt-1.5"><SelectField value={run.network} options={NETWORKS} onchange={(v) => (run.network = v)} /></div></div>
								<div><Label>Keyword clustering</Label><div class="mt-1.5"><SelectField value={run.clustering} options={CLUSTERING} onchange={(v) => (run.clustering = v)} /></div></div>
							</div>
							<div class="grid gap-4 md:grid-cols-3">
								<div>
									<Label for="run-max-kw">Maximum keywords</Label>
									<Input id="run-max-kw" class="mt-1.5" type="number" min="0" placeholder="0" bind:value={run.max_keywords} />
									<p class="mt-1.5 text-xs text-muted-foreground">0 = no limit.</p>
								</div>
								<div>
									<Label for="run-max-comp">Maximum competitor pages</Label>
									<Input id="run-max-comp" class="mt-1.5" type="number" min="0" placeholder="0" bind:value={run.max_competitor_pages} />
									<p class="mt-1.5 text-xs text-muted-foreground">0 = no limit.</p>
								</div>
								<div>
									<Label for="run-max-serp">Maximum SERP queries</Label>
									<Input id="run-max-serp" class="mt-1.5" type="number" min="0" placeholder="0" bind:value={run.max_serp_queries} />
									<p class="mt-1.5 text-xs text-muted-foreground">0 keeps live SERP off.</p>
								</div>
							</div>
							<div class="grid gap-2 md:grid-cols-2">
								<label class="flex items-center gap-2.5 text-sm">
									<input type="checkbox" class="size-4 accent-primary" bind:checked={run.include_adult} />
									Include adult keywords
								</label>
								<label class="flex items-start gap-2.5 text-sm">
									<input type="checkbox" class="mt-0.5 size-4 accent-primary" bind:checked={run.refresh} />
									<span>
										Refresh cached data
										<span class="block text-xs text-muted-foreground">Ignore cached research for this exact targeting and seeds.</span>
									</span>
								</label>
							</div>
						</div>
					{/if}
				</div>

				<div class="flex flex-wrap items-center gap-3">
					<Button type="submit" size="sm" disabled={runBusy}>
						{#if runBusy}<span class="size-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"></span>{/if}
						<Search class="size-4" />
						Find opportunities
					</Button>
					<span class="text-xs text-muted-foreground">Runs in the background — you can leave this page.</span>
				</div>
			</form>
		{/if}
	</section>

	<!-- Runs -->
	<section class="surface overflow-hidden">
		<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<div>
				<h3 class="font-semibold">Your opportunity searches</h3>
				<p class="mt-0.5 text-sm text-muted-foreground">Open one to see the ideas we found.</p>
			</div>
			<span class="text-xs tabular-nums text-muted-foreground">{runs.length}</span>
		</div>
		{#if runs.length}
			<div class="overflow-x-auto">
				<table class="w-full text-sm">
					<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
						<tr>
							<th class="px-4 py-2 font-medium">Name</th>
							<th class="px-4 py-2 font-medium">Status</th>
							<th class="hidden px-4 py-2 font-medium md:table-cell">Progress</th>
							<th class="hidden px-4 py-2 font-medium lg:table-cell">Created</th>
							<th class="px-4 py-2"></th>
						</tr>
					</thead>
					<tbody class="divide-y divide-border">
						{#each runs as r (r.id)}
							<tr class="transition-colors hover:bg-muted/30">
								<td class="px-4 py-2.5 text-sm font-medium">{r.name || "Research run"}</td>
								<td class="px-4 py-2.5"><StatusBadge status={r.status} /></td>
								<td class="hidden px-4 py-2.5 text-xs tabular-nums text-muted-foreground md:table-cell">{Math.trunc(Number(r.progress) || 0)}%</td>
								<td class="hidden px-4 py-2.5 text-xs text-muted-foreground lg:table-cell">{locDt(r.created)}</td>
								<td class="px-4 py-2.5 text-end">
									<Button variant="ghost" size="sm" href={`/projects/${projectId}/research/${r.id}`}>Open</Button>
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{:else}
			<div class="p-4">
				<Empty title="No research runs yet" hint="Start your first research run above — it collects keywords, analyzes your site and competitors, then proposes article opportunities." />
			</div>
		{/if}
	</section>
</div>
