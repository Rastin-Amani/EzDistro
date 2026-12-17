<script lang="ts">
	import { ChevronDown, RefreshCw, LoaderCircle } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Label } from "$lib/components/ui/label";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import { act, getPartial, isErrorEnvelope } from "$lib/api";
	import { emitRefresh } from "$lib/store.svelte";
	import { listOf } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	const ROLES = [
		{ key: "outline", label: "Outline model", withParams: true },
		{ key: "section", label: "Section writer model", withParams: true },
		{ key: "meta", label: "Meta/SEO model (optional)", withParams: true },
		{ key: "review", label: "Review model (optional)", withParams: true },
	];

	let settings = $derived<Record<string, any>>(ctx.settings ?? {});
	let globalDefaults = $derived<Record<string, any>>(ctx.global_defaults ?? {});
	let llmConnections = $derived(listOf<Record<string, any>>(ctx.llm_connections));
	let roleOptions = $derived<Record<string, any[]>>(ctx.role_options ?? {});
	let isAdmin = $derived(String(ctx.user?.role || "") === "admin");

	let form = $state<Record<string, string>>({});
	let openAdvanced = $state<Record<string, boolean>>({});

	$effect(() => {
		const s = settings;
		const next: Record<string, string> = {};
		for (const role of ROLES) {
			const opts = listOf<Record<string, any>>(roleOptions[role.key]);
			const selected = opts.find((o) => o.selected);
			next[`${role.key}_provider`] = String(selected?.id || "");
			next[`${role.key}_model`] = String(s[`${role.key}Model`] || selected?.model || "");
			next[`${role.key}_temperature`] = String(s[`${role.key}Temperature`] || 0.7);
			next[`${role.key}_max_tokens`] = String(s[`${role.key}MaxTokens`] || 4096);
			next[`${role.key}_timeout`] = String(s[`${role.key}Timeout`] || 120);
			next[`${role.key}_retry_attempts`] = String(s[`${role.key}Retry`]?.max_attempts || 3);
			next[`${role.key}_retry_base`] = String(s[`${role.key}Retry`]?.backoff_base || 30);
		}
		form = { ...form, ...next };
	});

	function optionsFor(role: string) {
		const opts = listOf<Record<string, any>>(roleOptions[role]);
		return [
			{ value: "", label: "— Global default —" },
			...opts.map((o) => ({ value: String(o.id || ""), label: `${o.name} — ${o.provider}` })),
		];
	}

	function onProviderChange(role: string, value: string) {
		form[`${role}_provider`] = value;
		const opt = listOf<Record<string, any>>(roleOptions[role]).find((o) => String(o.id) === value);
		if (opt?.model) form[`${role}_model`] = String(opt.model);
	}

	let fetching = $state("");
	let fetched = $state<Record<string, string[]>>({});
	async function fetchModels(role: string) {
		fetching = role;
		const env = await getPartial(`/projects/${projectId}/ai-models/${role}/models`);
		fetching = "";
		if (env.kind === "template") {
			const models = listOf<string>(env.context?.models).map(String);
			fetched = { ...fetched, [role]: models };
			if (!models.length) toast.info("No models returned — enter the model ID manually.");
		}
	}

	let saving = $state(false);
	async function save(e: SubmitEvent) {
		e.preventDefault();
		if (saving) return;
		saving = true;
		const env = await act(`/projects/${projectId}/ai-models`, form);
		saving = false;
	}

	// Global defaults (admin only)
	let gform = $state<Record<string, string>>({});
	$effect(() => {
		const g = globalDefaults;
		const next: Record<string, string> = {};
		for (const role of ROLES) {
			next[`${role.key}_provider`] = String(g[role.key]?.provider || "");
			next[`${role.key}_model`] = String(g[role.key]?.model || "");
		}
		gform = { ...gform, ...next };
	});
	let gsaving = $state(false);
	async function saveGlobal(e: SubmitEvent) {
		e.preventDefault();
		if (gsaving) return;
		gsaving = true;
		const env = await act(`/projects/${projectId}/ai-models/global`, gform);
		gsaving = false;
	}
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">AI models</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
		Per-role model overrides. Everything empty falls back to the global default; changing a model never rewrites past articles.
	</p>
</div>

<div class="flex flex-col gap-5">
	<form class="flex flex-col gap-4" onsubmit={save}>
		{#each ROLES as role (role.key)}
			{@const selectedOpt = listOf<Record<string, any>>(roleOptions[role.key]).find((o) => o.selected)}
			{@const gd = globalDefaults[role.key] ?? {}}
			<section class="surface overflow-hidden">
				<div class="border-b border-border px-5 py-3.5">
					<h3 class="mono-label text-muted-foreground">{role.label}</h3>
				</div>
				<div class="flex flex-col gap-3 p-5">
					<div class="grid grid-cols-1 gap-3 sm:grid-cols-3">
						<div class="min-w-0">
							<Label>Provider</Label>
							<div class="mt-1.5">
								<SelectField value={form[`${role.key}_provider`] ?? ""} options={optionsFor(role.key)} onchange={(v) => onProviderChange(role.key, v)} />
							</div>
							<span class="mt-1 block text-xs leading-relaxed text-muted-foreground">
								{#if listOf(roleOptions[role.key]).length}
									A connection from the Connections tab. Its saved model is used as the default.
								{:else}
									No LLM connection yet — add one on the Connections tab.
								{/if}
							</span>
						</div>
						<div class="min-w-0">
							<Label for={`model-${role.key}`}>Model</Label>
							<div class="mt-1.5 flex gap-2">
								<Input
									id={`model-${role.key}`}
									class="flex-1"
									dir="ltr"
									value={form[`${role.key}_model`] ?? ""}
									placeholder={String(gd.model || "")}
									list={`models-${role.key}`}
									oninput={(e) => (form[`${role.key}_model`] = (e.currentTarget as HTMLInputElement).value)}
								/>
								<Button type="button" variant="ghost" size="sm" onclick={() => fetchModels(role.key)} disabled={fetching === role.key}>
									<RefreshCw class={`size-3.5 ${fetching === role.key ? "animate-spin" : ""}`} />
									Fetch
								</Button>
							</div>
							<datalist id={`models-${role.key}`}>
								{#each fetched[role.key] ?? [] as m (m)}<option value={m}></option>{/each}
							</datalist>
							<span class="mt-1 block text-xs text-muted-foreground">You can enter the model ID manually.</span>
						</div>
						<div class="min-w-0">
							<Label>Global default</Label>
							<div class="mt-1.5 rounded-[10px] border border-border px-3 py-2.5 text-xs text-muted-foreground" dir="ltr">
								{#if gd.provider}
									{gd.provider} / {gd.model || "—"}
								{:else}
									— Not set —
								{/if}
							</div>
						</div>
					</div>

					<div class="border-t border-border pt-3">
						<button type="button" class="flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground" onclick={() => (openAdvanced = { ...openAdvanced, [role.key]: !openAdvanced[role.key] })}>
							<ChevronDown class={`size-3.5 transition-transform ${openAdvanced[role.key] ? "rotate-180" : ""}`} />
							Advanced — sampling, tokens, timeout &amp; retries
						</button>
						{#if openAdvanced[role.key]}
							<div class="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-5">
								<div>
									<Label for={`${role.key}-temp`}>Temperature</Label>
									<Input id={`${role.key}-temp`} class="mt-1.5" type="number" step="0.1" min="0" max="2" value={form[`${role.key}_temperature`] ?? "0.7"} oninput={(e) => (form[`${role.key}_temperature`] = (e.currentTarget as HTMLInputElement).value)} />
									<span class="mt-1 block text-[0.7rem] leading-relaxed text-muted-foreground">0 deterministic, 2 creative. 0.6–0.8 usually works well.</span>
								</div>
								<div>
									<Label for={`${role.key}-tokens`}>Max tokens</Label>
									<Input id={`${role.key}-tokens`} class="mt-1.5" type="number" value={form[`${role.key}_max_tokens`] ?? "4096"} oninput={(e) => (form[`${role.key}_max_tokens`] = (e.currentTarget as HTMLInputElement).value)} />
									<span class="mt-1 block text-[0.7rem] leading-relaxed text-muted-foreground">Output token cap per call. Must not exceed the model's capacity.</span>
								</div>
								<div>
									<Label for={`${role.key}-timeout`}>Timeout (seconds)</Label>
									<Input id={`${role.key}-timeout`} class="mt-1.5" type="number" value={form[`${role.key}_timeout`] ?? "120"} oninput={(e) => (form[`${role.key}_timeout`] = (e.currentTarget as HTMLInputElement).value)} />
									<span class="mt-1 block text-[0.7rem] leading-relaxed text-muted-foreground">Maximum wait for a provider response before an error is raised.</span>
								</div>
								<div>
									<Label for={`${role.key}-attempts`}>Max attempts</Label>
									<Input id={`${role.key}-attempts`} class="mt-1.5" type="number" value={form[`${role.key}_retry_attempts`] ?? "3"} oninput={(e) => (form[`${role.key}_retry_attempts`] = (e.currentTarget as HTMLInputElement).value)} />
									<span class="mt-1 block text-[0.7rem] leading-relaxed text-muted-foreground">Number of retries on transient errors.</span>
								</div>
								<div>
									<Label for={`${role.key}-base`}>Base delay (s)</Label>
									<Input id={`${role.key}-base`} class="mt-1.5" type="number" value={form[`${role.key}_retry_base`] ?? "30"} oninput={(e) => (form[`${role.key}_retry_base`] = (e.currentTarget as HTMLInputElement).value)} />
									<span class="mt-1 block text-[0.7rem] leading-relaxed text-muted-foreground">Initial delay before a retry; grows exponentially with each failure.</span>
								</div>
							</div>
						{/if}
					</div>
				</div>
			</section>
		{/each}

		<div class="sticky bottom-0 z-10 -mx-1 flex justify-end border-t border-border bg-background/95 px-1 py-3 backdrop-blur">
			<Button type="submit" disabled={saving}>
				{#if saving}<LoaderCircle class="size-4 animate-spin" />{/if}
				Save models
			</Button>
		</div>
	</form>

	{#if isAdmin}
		<section class="surface overflow-hidden">
			<div class="border-b border-border px-5 py-3.5">
				<h3 class="mono-label text-muted-foreground">Global defaults (admin only)</h3>
			</div>
			<div class="flex flex-col gap-3 p-5">
				<p class="text-xs text-muted-foreground">Values that all new projects use as defaults; project settings always take precedence.</p>
				<form class="grid grid-cols-2 gap-3 sm:grid-cols-4" onsubmit={saveGlobal}>
					{#each ROLES as role (role.key)}
						<div class="flex flex-col gap-2 rounded-[10px] border border-border p-3">
							<span class="text-xs font-semibold">{role.key}</span>
							<Input class="h-8 text-xs" dir="ltr" placeholder="provider" value={gform[`${role.key}_provider`] ?? ""} oninput={(e) => (gform[`${role.key}_provider`] = (e.currentTarget as HTMLInputElement).value)} />
							<Input class="h-8 text-xs" dir="ltr" placeholder="model" value={gform[`${role.key}_model`] ?? ""} oninput={(e) => (gform[`${role.key}_model`] = (e.currentTarget as HTMLInputElement).value)} />
						</div>
					{/each}
					<div class="col-span-2 flex justify-end sm:col-span-4">
						<Button type="button" variant="ghost" size="sm" onclick={() => (gform = { ...gform })} class="hidden" aria-hidden="true"></Button>
						<Button type="submit" variant="outline" size="sm" disabled={gsaving}>Save defaults</Button>
					</div>
				</form>
			</div>
		</section>
	{/if}
</div>
