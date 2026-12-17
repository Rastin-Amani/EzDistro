<script lang="ts">
	import { onDestroy } from "svelte";
	import { ChevronDown, Sparkles, Save, CheckCircle2, AlertCircle, LoaderCircle } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Textarea } from "$lib/components/ui/textarea";
	import { Switch } from "$lib/components/ui/switch";
	import * as Collapsible from "$lib/components/ui/collapsible";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import { runAction, getPartial, isErrorEnvelope } from "$lib/api";
	import { emitRefresh } from "$lib/store.svelte";
	import { listOf, toOptions, toInt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let settings = $derived<Record<string, any>>(ctx.settings ?? {});
	let schedules = $derived(listOf<Record<string, any>>(ctx.schedules));
	let countries = $derived(toOptions(ctx.countries));
	let locales = $derived(toOptions(ctx.locales));
	let rerankerConnections = $derived(listOf<Record<string, any>>(ctx.reranker_connections));

	let sched = (kind: string) => schedules.find((s) => s.kind === kind);

	let f = $state({
		embedding_model: "",
		embedding_dimensions: "1536",
		target_locale: "",
		target_country: "",
		target_audience: "",
		brand_name: "",
		product_context: "",
		preferred_terminology: "",
		forbidden_terminology: "",
		url_policy: "",
		landing_page_url: "",
		multilingual_stack: "none",
		multilingual_default_lang: "",
		multilingual_languages: "",
		chunk_size: "500",
		chunk_overlap: "100",
		separator_strategy: "auto",
		max_chunk_count: "0",
		retrieval_top_k: "20",
		similarity_threshold: "0.35",
		reranking_enabled: false,
		reranker_provider: "",
		reranker_model: "rerank-v4.0",
		reranker_top_n: "8",
		context_max_links: "5",
		context_max_passages: "5",
		context_max_chars: "4000",
		generation_concurrency: "2",
		min_article_words: "300",
		retry_max_attempts: "3",
		retry_backoff_base: "30",
		retry_backoff_max: "3600",
		publishing_mode: "draft",
		default_category: "",
		autosave_enabled: false,
		autosave_interval_minutes: "5",
		auto_publish_enabled: false,
		auto_publish_min_score: "90",
		auto_publish_max_attempts: "3",
		schedule_index_enabled: false,
		schedule_index_interval: "1440",
		schedule_write_enabled: false,
		schedule_write_interval: "1440",
		schedule_publish_enabled: false,
		schedule_publish_interval: "1440",
	});

	let open = $state<Record<string, boolean>>({
		basics: true,
		brand: false,
		multilingual: false,
		retrieval: false,
		publishing: false,
		scheduling: false,
	});

	let saveBusy = $state(false);
	let saveError = $state("");

	$effect(() => {
		const s = settings;
		const ml = (s.multilingual ?? {}) as Record<string, any>;
		const pairs = listOf<Record<string, any>>(ml.languages);
		const embModel = s.embeddingModel || ctx.embedding_connection?.model || "";
		const dims = s.embeddingDimensions || ctx.embedding_model_dimensions?.[embModel] || 1536;
		const rp = (s.retryPolicy ?? {}) as Record<string, any>;
		const au = (s.autosave ?? {}) as Record<string, any>;
		const ap = (s.autoPublish ?? {}) as Record<string, any>;
		f.embedding_model = String(embModel);
		f.embedding_dimensions = String(dims);
		f.target_locale = String(s.targetLocale || "");
		f.target_country = String(s.targetCountry || "");
		f.target_audience = String(s.targetAudience || "");
		f.brand_name = String(s.brandName || "");
		f.product_context = String(s.productContext || "");
		f.preferred_terminology = String(s.preferredTerminology || "");
		f.forbidden_terminology = String(s.forbiddenTerminology || "");
		f.url_policy = String(s.urlPolicy || "");
		f.landing_page_url = String(s.landingPageUrl || "");
		f.multilingual_stack = String(ml.stack || "none");
		f.multilingual_default_lang = String(ml.defaultLang || "");
		f.multilingual_languages = pairs.map((p) => `${p.locale}:${p.lang}`).join(", ");
		f.chunk_size = String(s.chunkSize ?? 500);
		f.chunk_overlap = String(s.chunkOverlap ?? 100);
		f.separator_strategy = String(s.separatorStrategy || "auto");
		f.max_chunk_count = String(s.maxChunkCount ?? 0);
		f.retrieval_top_k = String(s.retrievalTopK ?? 20);
		f.similarity_threshold = String(s.similarityThreshold ?? 0.35);
		f.reranking_enabled = !!s.rerankingEnabled;
		f.reranker_provider = String(s.rerankerProvider || "");
		f.reranker_model = String(s.rerankerModel || "rerank-v4.0");
		f.reranker_top_n = String(s.rerankerTopN ?? 8);
		f.context_max_links = String(s.contextMaxLinks ?? 5);
		f.context_max_passages = String(s.contextMaxPassages ?? 5);
		f.context_max_chars = String(s.contextMaxChars ?? 4000);
		f.generation_concurrency = String(s.generationConcurrency ?? 2);
		f.min_article_words = String(s.minArticleWords ?? 300);
		f.retry_max_attempts = String(rp.max_attempts ?? 3);
		f.retry_backoff_base = String(rp.backoff_base ?? 30);
		f.retry_backoff_max = String(rp.backoff_max ?? 3600);
		f.publishing_mode = String(s.publishingMode || "draft");
		f.default_category = String(s.defaultCategory || "");
		f.autosave_enabled = au.enabled !== undefined ? !!au.enabled : false;
		f.autosave_interval_minutes = String(au.interval_minutes ?? s.autosaveIntervalMinutes ?? 5);
		f.auto_publish_enabled = !!ap.enabled;
		f.auto_publish_min_score = String(ap.min_score ?? 90);
		f.auto_publish_max_attempts = String(ap.max_attempts ?? 3);
		const si = sched("index"), sw = sched("write"), sp = sched("publish");
		f.schedule_index_enabled = !!si?.enabled;
		f.schedule_index_interval = String(si?.intervalMinutes ?? 1440);
		f.schedule_write_enabled = !!sw?.enabled;
		f.schedule_write_interval = String(sw?.intervalMinutes ?? 1440);
		f.schedule_publish_enabled = !!sp?.enabled;
		f.schedule_publish_interval = String(sp?.intervalMinutes ?? 1440);
	});

	// Landing page status
	let landing = $state<Record<string, any>>((settings.productProfile ?? {}) as Record<string, any>);
	let landingQueued = $state(false);
	let landingBusy = $state(false);
	let landingTimer: ReturnType<typeof setInterval> | null = null;

	$effect(() => {
		landing = (settings.productProfile ?? {}) as Record<string, any>;
		if (landing.status === "running" && !landingTimer) startPolling();
	});

	function startPolling() {
		if (landingTimer) clearInterval(landingTimer);
		landingTimer = setInterval(async () => {
			const env = await getPartial(`/projects/${projectId}/settings/landing-page/status`, true);
			if (env.kind === "template") {
				const profile = (env.context?.settings?.productProfile ?? {}) as Record<string, any>;
				landing = profile;
				if (profile.status !== "running") stopPolling();
			}
		}, 3000);
	}
	function stopPolling() {
		if (landingTimer) clearInterval(landingTimer);
		landingTimer = null;
	}
	onDestroy(stopPolling);

	async function analyzeLanding() {
		if (landingBusy) return;
		landingBusy = true;
		const env = await runAction(`/projects/${projectId}/settings/landing-page/analyze`, { landing_page_url: f.landing_page_url });
		landingBusy = false;
		if (env.kind === "template") {
			const profile = (env.context?.settings?.productProfile ?? {}) as Record<string, any>;
			landing = profile.status ? profile : { ...profile, status: "running" };
			if (env.context?.queued) landing.status = "running";
			startPolling();
		}
	}
	let landingStatus = $derived(landing.status || (landingQueued ? "running" : ""));
	let landingData = $derived((landing.profile && typeof landing.profile === "object" ? landing.profile : {}) as Record<string, any>);

	async function save(e: SubmitEvent) {
		e.preventDefault();
		if (saveBusy) return;
		saveBusy = true;
		saveError = "";
		const payload = {
			...f,
			reranking_enabled: f.reranking_enabled,
			autosave_enabled: f.autosave_enabled,
			auto_publish_enabled: f.auto_publish_enabled,
			schedule_index_enabled: f.schedule_index_enabled,
			schedule_write_enabled: f.schedule_write_enabled,
			schedule_publish_enabled: f.schedule_publish_enabled,
		};
		const env = await runAction(`/projects/${projectId}/settings`, payload);
		saveBusy = false;
		if (isErrorEnvelope(env)) {
			saveError = env.kind === "error" ? env.message || "Could not save settings." : "Could not save settings.";
			return;
		}
		emitRefresh("refresh");
	}

	let chunkRatio = $derived.by(() => {
		const cs = toInt(f.chunk_size, 0);
		const co = toInt(f.chunk_overlap, 0);
		if (!cs) return "";
		return `${Math.round((co / cs) * 100)}% overlap`;
	});

	const stackOptions = [
		{ value: "none", label: "None (single language)" },
		{ value: "polylang", label: "Polylang (free)" },
	];
	const separatorOptions = [
		{ value: "auto", label: "Auto (paragraph → sentence)" },
		{ value: "paragraph", label: "Paragraph" },
		{ value: "sentence", label: "Sentence" },
		{ value: "word", label: "Word" },
	];
	const modeOptions = [
		{ value: "draft", label: "Draft" },
		{ value: "publish", label: "Live publish" },
	];
</script>

<div class="mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="text-xl font-bold tracking-[-0.02em]">Settings</h2>
		<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Project essentials first — model, retrieval, publishing and scheduling live in the groups below.</p>
	</div>
	<Button variant="ghost" size="sm" href={`/projects/${projectId}?tab=ai_models`}>AI model roles →</Button>
</div>

<form onsubmit={save} class="flex flex-col gap-4">
	<!-- Basics -->
	<div class="overflow-hidden rounded-xl border border-border bg-card">
		<button type="button" class="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-start" onclick={() => (open.basics = !open.basics)}>
			<span>
				<span class="block text-sm font-semibold">Basics</span>
				<span class="mt-0.5 block text-xs text-muted-foreground">Embedding, locale and audience</span>
			</span>
			<ChevronDown class={`size-4 flex-none text-muted-foreground transition-transform ${open.basics ? "rotate-180" : ""}`} />
		</button>
		{#if open.basics}
			<div class="grid grid-cols-1 gap-4 border-t border-border p-5 sm:grid-cols-2">
				<label class="flex min-w-0 flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Embedding model</span>
					<Input bind:value={f.embedding_model} dir="ltr" placeholder="text-embedding-3-small" list="embedding-model-list" />
					<datalist id="embedding-model-list">
						{#each Object.entries(ctx.embedding_model_dimensions ?? {}) as [model, dims] (model)}
							<option value={model} label={`${dims} dims`}>{model} — {dims} dims</option>
						{/each}
					</datalist>
					<span class="text-xs text-muted-foreground">
						{#if ctx.embedding_connection}From connection {ctx.embedding_connection.name}{:else}Converts text to vectors for semantic search.{/if}
					</span>
				</label>
				<label class="flex min-w-0 flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Dimensions</span>
					<Input id="embedding_dimensions" name="embedding_dimensions" type="number" bind:value={f.embedding_dimensions} />
					<span class="text-xs leading-relaxed text-muted-foreground">Changing the model or dimensions creates a new vector space — a full reindex is required.</span>
				</label>
				<div class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Target locale</span>
					<SelectField bind:value={f.target_locale} options={[{ value: "", label: "Not set" }, ...locales]} placeholder="Not set" />
					<span class="text-xs text-muted-foreground">fa-IR, en-US, de-DE…</span>
				</div>
				<div class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Target country / market</span>
					<SelectField bind:value={f.target_country} options={[{ value: "", label: "Not set" }, ...countries]} placeholder="Not set" />
				</div>
				<label class="flex min-w-0 flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Target audience</span>
					<Input bind:value={f.target_audience} placeholder="gym owners, beginner gardeners…" />
				</label>
				<label class="flex min-w-0 flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Brand name</span>
					<Input bind:value={f.brand_name} placeholder="Defaults to the website name" />
					<span class="text-xs text-muted-foreground">Defaults to the website name.</span>
				</label>
				<label class="flex min-w-0 flex-col gap-1.5 sm:col-span-2">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Product context</span>
					<Textarea bind:value={f.product_context} rows={3} placeholder="What the brand sells and who it serves…" />
					<span class="text-xs text-muted-foreground">One or two sentences that keep research and examples grounded.</span>
				</label>
			</div>
		{/if}
	</div>

	<!-- Language & brand voice -->
	<div class="overflow-hidden rounded-xl border border-border bg-card">
		<button type="button" class="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-start" onclick={() => (open.brand = !open.brand)}>
			<span>
				<span class="block text-sm font-semibold">Language &amp; brand voice</span>
				<span class="mt-0.5 block text-xs text-muted-foreground">Terminology and the landing-page analysis</span>
			</span>
			<ChevronDown class={`size-4 flex-none text-muted-foreground transition-transform ${open.brand ? "rotate-180" : ""}`} />
		</button>
		{#if open.brand}
			<div class="flex flex-col gap-4 border-t border-border p-5">
				<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
					<label class="flex min-w-0 flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Preferred terminology</span>
						<Input bind:value={f.preferred_terminology} />
						<span class="text-xs text-muted-foreground">Comma separated.</span>
					</label>
					<label class="flex min-w-0 flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Forbidden terminology</span>
						<Input bind:value={f.forbidden_terminology} />
						<span class="text-xs text-muted-foreground">Comma separated.</span>
					</label>
					<label class="flex min-w-0 flex-col gap-1.5 sm:col-span-2">
						<span class="text-[0.8125rem] font-medium text-foreground/85">URL policy</span>
						<Input bind:value={f.url_policy} />
						<span class="text-xs text-muted-foreground">Slug convention for non-Latin scripts.</span>
					</label>
				</div>

				<div class="flex flex-col gap-3 rounded-xl border border-border bg-muted/25 p-4">
					<div>
						<p class="text-sm font-semibold">Landing page analysis</p>
						<p class="mt-0.5 text-xs text-muted-foreground">Crawls the page once and stores the product context used in every article.</p>
					</div>
					<div class="flex flex-col gap-3 sm:flex-row sm:items-end">
						<label class="flex min-w-0 max-w-md flex-1 flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Landing page URL</span>
							<Input bind:value={f.landing_page_url} dir="ltr" placeholder="https://example.com" />
						</label>
						<Button type="button" size="sm" class="shrink-0" onclick={analyzeLanding} disabled={landingBusy}>
							{#if landingBusy}<LoaderCircle class="size-4 animate-spin" />{:else}<Sparkles class="size-4" />{/if}
							Analyse page
						</Button>
					</div>
					<div class="rounded-xl border border-border bg-card p-3 text-sm">
						{#if landingStatus === "ready"}
							<div class="flex items-start gap-2">
								<CheckCircle2 class="mt-0.5 size-4 flex-none text-success" />
								<div class="min-w-0">
									<p class="font-medium">{landingData.brand || "Product profile ready"} <span class="font-normal text-muted-foreground">— {listOf(landingData.products).length} {listOf(landingData.products).length === 1 ? "product" : "products"}</span></p>
									{#if landingData.summary}<p class="mt-0.5 leading-relaxed text-muted-foreground">{landingData.summary}</p>{/if}
									<p class="mt-1 text-xs text-muted-foreground">Source: {landing.source || ""}</p>
								</div>
							</div>
						{:else if landingStatus === "running"}
							<div class="flex items-center gap-2 text-muted-foreground"><LoaderCircle class="size-4 animate-spin" /> Analysing the landing page…</div>
						{:else if landingStatus === "failed"}
							<div class="flex items-start gap-2">
								<AlertCircle class="mt-0.5 size-4 flex-none text-destructive" />
								<div><p class="font-medium text-destructive">Analysis failed</p><p class="mt-0.5 leading-relaxed text-muted-foreground">{landing.error || "Unknown error"}</p></div>
							</div>
						{:else}
							<p class="leading-relaxed text-muted-foreground">Not analysed yet. Save the URL, then analyse the page to extract the product context used in every article.</p>
						{/if}
					</div>
				</div>
			</div>
		{/if}
	</div>

	<!-- Multilingual -->
	<div class="overflow-hidden rounded-xl border border-border bg-card">
		<button type="button" class="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-start" onclick={() => (open.multilingual = !open.multilingual)}>
			<span>
				<span class="block text-sm font-semibold">Multilingual</span>
				<span class="mt-0.5 block text-xs text-muted-foreground">One project per locale — Polylang, maximum 10</span>
			</span>
			<ChevronDown class={`size-4 flex-none text-muted-foreground transition-transform ${open.multilingual ? "rotate-180" : ""}`} />
		</button>
		{#if open.multilingual}
			<div class="grid grid-cols-1 gap-4 border-t border-border p-5 sm:grid-cols-2">
				<div class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">WordPress multilingual stack</span>
					<SelectField bind:value={f.multilingual_stack} options={stackOptions} />
					<span class="text-xs text-muted-foreground">Polylang needs the bundled mu-plugin for translation linking.</span>
				</div>
				<label class="flex min-w-0 flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Default Polylang code</span>
					<Input bind:value={f.multilingual_default_lang} dir="ltr" placeholder="en" />
					<span class="text-xs text-muted-foreground">Not the BCP-47 locale — Polylang uses en, fa, pt_BR…</span>
				</label>
				<label class="flex min-w-0 flex-col gap-1.5 sm:col-span-2">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Languages (locale:Polylang code)</span>
					<Textarea bind:value={f.multilingual_languages} rows={2} dir="ltr" placeholder="en_US:en, fa_IR:fa" />
					<span class="text-xs leading-relaxed text-muted-foreground">Comma separated, maximum 10. One project per locale; research and Search Console stay per project.</span>
				</label>
			</div>
		{/if}
	</div>

	<!-- Retrieval & chunking -->
	<div class="overflow-hidden rounded-xl border border-border bg-card">
		<button type="button" class="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-start" onclick={() => (open.retrieval = !open.retrieval)}>
			<span>
				<span class="block text-sm font-semibold">Retrieval &amp; chunking</span>
				<span class="mt-0.5 block text-xs text-muted-foreground">How documents are split and searched</span>
			</span>
			<ChevronDown class={`size-4 flex-none text-muted-foreground transition-transform ${open.retrieval ? "rotate-180" : ""}`} />
		</button>
		{#if open.retrieval}
			<div class="flex flex-col gap-5 border-t border-border p-5">
				<div>
					<p class="mb-3 mono-label text-muted-foreground">Chunking</p>
					<div class="grid grid-cols-2 gap-4 sm:grid-cols-4">
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Chunk size (words)</span>
							<Input type="number" bind:value={f.chunk_size} />
							<span class="text-xs text-muted-foreground">Smaller = more precise, more expensive.</span>
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Overlap</span>
							<Input type="number" bind:value={f.chunk_overlap} />
							<span class="text-xs text-muted-foreground">{chunkRatio || "15–20% of chunk size."}</span>
						</label>
						<div class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Splitter strategy</span>
							<SelectField bind:value={f.separator_strategy} options={separatorOptions} />
						</div>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Max chunks (0 = unlimited)</span>
							<Input type="number" bind:value={f.max_chunk_count} />
						</label>
					</div>
				</div>
				<div class="border-t border-border pt-4">
					<p class="mb-3 mono-label text-muted-foreground">Retrieval &amp; reranking</p>
					<div class="grid grid-cols-2 gap-4 sm:grid-cols-4">
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Candidates (Top K)</span>
							<Input type="number" bind:value={f.retrieval_top_k} />
							<span class="text-xs text-muted-foreground">Fetched before reranking.</span>
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Similarity threshold</span>
							<Input type="number" step="0.05" bind:value={f.similarity_threshold} />
							<span class="text-xs text-muted-foreground">0–1. Higher = fewer, more precise.</span>
						</label>
						<div class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Rerank</span>
							<label class="flex h-10 items-center gap-2 rounded-[10px] border border-input bg-card px-3">
								<Switch bind:checked={f.reranking_enabled} />
								<span class="text-sm text-muted-foreground">{f.reranking_enabled ? "Active" : "Inactive"}</span>
							</label>
						</div>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Results after rerank</span>
							<Input type="number" bind:value={f.reranker_top_n} />
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Rerank model</span>
							<Input bind:value={f.reranker_model} dir="ltr" placeholder="rerank-v4.0" />
						</label>
						<div class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Rerank provider</span>
							<SelectField
								bind:value={f.reranker_provider}
								options={[{ value: "", label: "— Select a connection —" }, ...rerankerConnections.map((c) => ({ value: String(c.id), label: `${c.name} — ${c.provider}` }))]}
							/>
							{#if !rerankerConnections.length}<span class="text-xs text-muted-foreground">No reranker connection yet — add one on the Connections tab.</span>{/if}
						</div>
					</div>
				</div>
				<div class="border-t border-border pt-4">
					<p class="mb-3 mono-label text-muted-foreground">Prompt context budget</p>
					<div class="grid grid-cols-2 gap-4 sm:grid-cols-3">
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Max internal links</span>
							<Input type="number" bind:value={f.context_max_links} />
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Max related chunks</span>
							<Input type="number" bind:value={f.context_max_passages} />
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Max characters</span>
							<Input type="number" bind:value={f.context_max_chars} />
						</label>
					</div>
				</div>
			</div>
		{/if}
	</div>

	<!-- Publishing & automation -->
	<div class="overflow-hidden rounded-xl border border-border bg-card">
		<button type="button" class="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-start" onclick={() => (open.publishing = !open.publishing)}>
			<span>
				<span class="block text-sm font-semibold">Publishing &amp; automation</span>
				<span class="mt-0.5 block text-xs text-muted-foreground">Concurrency, autosave and auto-publish</span>
			</span>
			<ChevronDown class={`size-4 flex-none text-muted-foreground transition-transform ${open.publishing ? "rotate-180" : ""}`} />
		</button>
		{#if open.publishing}
			<div class="flex flex-col gap-5 border-t border-border p-5">
				<div class="grid grid-cols-2 gap-4 sm:grid-cols-3">
					<label class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Concurrent section generation</span>
						<Input type="number" bind:value={f.generation_concurrency} />
						<span class="text-xs text-muted-foreground">Higher = faster but more cost.</span>
					</label>
					<label class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Minimum article words</span>
						<Input type="number" bind:value={f.min_article_words} />
					</label>
					<div class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Publish mode</span>
						<SelectField bind:value={f.publishing_mode} options={modeOptions} />
					</div>
					<label class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">WordPress category</span>
						<Input bind:value={f.default_category} />
						<span class="text-xs leading-relaxed text-muted-foreground">Pinned for every article. Leave blank to pick from your site’s categories.</span>
					</label>
					<div class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Autosave</span>
						<label class="flex h-10 items-center gap-2 rounded-[10px] border border-input bg-card px-3">
							<Switch bind:checked={f.autosave_enabled} />
							<span class="text-sm text-muted-foreground">{f.autosave_enabled ? "Active" : "Inactive"}</span>
						</label>
					</div>
					<label class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Autosave interval (minutes)</span>
						<Input type="number" bind:value={f.autosave_interval_minutes} />
					</label>
				</div>
				<div class="border-t border-border pt-4">
					<p class="mb-3 mono-label text-muted-foreground">Auto-publish</p>
					<div class="grid grid-cols-2 gap-4 sm:grid-cols-3">
						<div class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Auto-publish</span>
							<label class="flex h-10 items-center gap-2 rounded-[10px] border border-input bg-card px-3">
								<Switch bind:checked={f.auto_publish_enabled} />
								<span class="text-sm text-muted-foreground">{f.auto_publish_enabled ? "Active" : "Inactive"}</span>
							</label>
							<span class="text-xs leading-relaxed text-muted-foreground">Scheduled articles go straight to WordPress without review.</span>
						</div>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Minimum SEO score</span>
							<Input type="number" bind:value={f.auto_publish_min_score} />
							<span class="text-xs text-muted-foreground">Below this, the article is rewritten.</span>
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Max rewrites</span>
							<Input type="number" bind:value={f.auto_publish_max_attempts} />
							<span class="text-xs text-muted-foreground">Then it is left for human review.</span>
						</label>
					</div>
				</div>
			</div>
		{/if}
	</div>

	<!-- Scheduling & retry -->
	<div class="overflow-hidden rounded-xl border border-border bg-card">
		<button type="button" class="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-start" onclick={() => (open.scheduling = !open.scheduling)}>
			<span>
				<span class="block text-sm font-semibold">Scheduling &amp; retry</span>
				<span class="mt-0.5 block text-xs text-muted-foreground">Automatic runs and transient-error handling</span>
			</span>
			<ChevronDown class={`size-4 flex-none text-muted-foreground transition-transform ${open.scheduling ? "rotate-180" : ""}`} />
		</button>
		{#if open.scheduling}
			<div class="flex flex-col gap-5 border-t border-border p-5">
				<div class="grid grid-cols-2 gap-4 sm:grid-cols-3">
					<div class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Auto-indexing</span>
						<label class="flex h-10 items-center gap-2 rounded-[10px] border border-input bg-card px-3">
							<Switch bind:checked={f.schedule_index_enabled} />
							<span class="text-sm text-muted-foreground">{f.schedule_index_enabled ? "Active" : "Inactive"}</span>
						</label>
					</div>
					<label class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Indexing interval (minutes)</span>
						<Input type="number" bind:value={f.schedule_index_interval} />
					</label>
					<div class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Auto-writing</span>
						<label class="flex h-10 items-center gap-2 rounded-[10px] border border-input bg-card px-3">
							<Switch bind:checked={f.schedule_write_enabled} />
							<span class="text-sm text-muted-foreground">{f.schedule_write_enabled ? "Active" : "Inactive"}</span>
						</label>
					</div>
					<label class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Writing interval (minutes)</span>
						<Input type="number" bind:value={f.schedule_write_interval} />
					</label>
					<div class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Auto-publishing</span>
						<label class="flex h-10 items-center gap-2 rounded-[10px] border border-input bg-card px-3">
							<Switch bind:checked={f.schedule_publish_enabled} />
							<span class="text-sm text-muted-foreground">{f.schedule_publish_enabled ? "Active" : "Inactive"}</span>
						</label>
					</div>
					<label class="flex flex-col gap-1.5">
						<span class="text-[0.8125rem] font-medium text-foreground/85">Publishing interval (minutes)</span>
						<Input type="number" bind:value={f.schedule_publish_interval} />
					</label>
				</div>
				<p class="text-xs leading-relaxed text-muted-foreground">Auto-publishing posts one ready article per interval (oldest first, at or above the score floor below), then indexes it into the knowledge base and builds its inbound internal links. It needs Auto-publish enabled.</p>
				<div class="border-t border-border pt-4">
					<p class="mb-3 mono-label text-muted-foreground">Retry on transient errors</p>
					<div class="grid grid-cols-2 gap-4 sm:grid-cols-3">
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Max attempts</span>
							<Input type="number" bind:value={f.retry_max_attempts} />
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Base delay (seconds)</span>
							<Input type="number" bind:value={f.retry_backoff_base} />
							<span class="text-xs text-muted-foreground">Grows exponentially.</span>
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Delay cap (seconds)</span>
							<Input type="number" bind:value={f.retry_backoff_max} />
						</label>
					</div>
				</div>
			</div>
		{/if}
	</div>

	{#if saveError}<p class="rounded-[10px] border border-destructive/25 bg-destructive/5 px-3 py-2 text-sm text-destructive" role="alert">{saveError}</p>{/if}

	<div class="sticky bottom-4 z-10 flex items-center justify-end gap-2 rounded-xl border border-border bg-card/95 p-3 shadow-sm backdrop-blur">
		<Button type="submit" disabled={saveBusy}>
			{#if saveBusy}<LoaderCircle class="size-4 animate-spin" />{:else}<Save class="size-4" />{/if}
			{saveBusy ? "Saving…" : "Save settings"}
		</Button>
	</div>
</form>
