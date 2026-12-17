<script lang="ts">
	import { ChevronDown, Image as ImageIcon, LoaderCircle, Save } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Switch } from "$lib/components/ui/switch";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import { runAction, isErrorEnvelope } from "$lib/api";
	import { emitRefresh } from "$lib/store.svelte";
	import { listOf } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();
	let settings = $derived<Record<string, any>>(ctx.settings ?? {});
	let style = $derived<Record<string, any>>((settings.imageStyle ?? {}) as Record<string, any>);

	const optList = (key: string) =>
		listOf<Record<string, any>>(ctx.image_role_options?.[key]).map((o) => ({
			value: String(o.id ?? ""),
			label: `${o.name || o.provider} — ${o.provider || ""}`,
			model: String(o.model || ""),
		}));

	let coverOpts = $derived(optList("imageCoverProvider"));
	let interiorOpts = $derived(optList("imageInteriorProvider"));
	let fallbackOpts = $derived(optList("imageFallbackProvider"));

	let f = $state({
		image_cover_provider: "",
		image_cover_model: "",
		image_interior_provider: "",
		image_interior_model: "",
		image_fallback_provider: "",
		image_fallback_model: "",
		image_cover_aspect_ratio: "16:9",
		image_interior_aspect_ratio: "16:9",
		image_cover_min_width: "1200",
		image_max_interior_images: "4",
		image_max_retries: "3",
		image_optimization_format: "webp",
		image_ai_qa_enabled: false,
		image_prompt_language: "en",
		style_tone: "",
		style_palette: "",
		style_lighting: "",
		style_negative: "",
		style_prohibited: "",
	});
	let advancedOpen = $state(false);
	let styleOpen = $state(false);
	let busy = $state(false);
	let testBusy = $state(false);
	let testResult = $state<Record<string, any> | null>(null);

	$effect(() => {
		const s = settings;
		const st = (s.imageStyle ?? {}) as Record<string, any>;
		const cover = listOf<Record<string, any>>(ctx.image_role_options?.imageCoverProvider).find((o) => o.selected);
		const interior = listOf<Record<string, any>>(ctx.image_role_options?.imageInteriorProvider).find((o) => o.selected);
		const fb = listOf<Record<string, any>>(ctx.image_role_options?.imageFallbackProvider).find((o) => o.selected);
		f.image_cover_provider = String(cover?.id ?? "");
		f.image_cover_model = String(s.imageCoverModel || cover?.model || "");
		f.image_interior_provider = String(interior?.id ?? "");
		f.image_interior_model = String(s.imageInteriorModel || interior?.model || "");
		f.image_fallback_provider = String(fb?.id ?? "");
		f.image_fallback_model = String(s.imageFallbackModel || "");
		f.image_cover_aspect_ratio = String(s.imageCoverAspectRatio || "16:9");
		f.image_interior_aspect_ratio = String(s.imageInteriorAspectRatio || "16:9");
		f.image_cover_min_width = String(s.imageCoverMinWidth || 1200);
		f.image_max_interior_images = String(s.imageMaxInteriorImages ?? 4);
		f.image_max_retries = String(s.imageMaxRetries || 3);
		f.image_optimization_format = String(s.imageOptimizationFormat || "webp");
		f.image_ai_qa_enabled = !!s.imageAiQaEnabled;
		f.image_prompt_language = String(s.imagePromptLanguage || "en");
		f.style_tone = String(st.tone || "");
		f.style_palette = String(st.palette || "");
		f.style_lighting = String(st.lighting || "");
		f.style_negative = String(st.negative_prompt || "");
		f.style_prohibited = String(st.prohibited || "");
	});

	function providerChanged(role: "cover" | "interior" | "fallback", id: string) {
		const list = role === "cover" ? coverOpts : role === "interior" ? interiorOpts : fallbackOpts;
		const found = list.find((o) => o.value === id);
		if (found) {
			if (role === "cover") f.image_cover_model = found.model;
			else if (role === "interior") f.image_interior_model = found.model;
			else f.image_fallback_model = found.model;
		}
	}

	async function save(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		const env = await runAction(`/projects/${projectId}/settings/images`, f);
		busy = false;
		if (!isErrorEnvelope(env)) emitRefresh("refresh");
	}

	async function testImage() {
		testBusy = true;
		testResult = null;
		const env = await runAction(`/projects/${projectId}/settings/images/test`, {});
		testBusy = false;
		if (env.kind === "template") {
			testResult = env.context ?? {};
			if (testResult.error) toast.error(String(testResult.error));
			else toast.success("Image generation test completed successfully");
		}
	}

	const formatOptions = [
		{ value: "webp", label: "WebP" },
		{ value: "avif", label: "AVIF" },
		{ value: "jpeg", label: "JPEG" },
	];
	const langOptions = [
		{ value: "en", label: "English" },
		{ value: "fa", label: "Persian" },
	];
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">Images</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Settings for generating and publishing article images (cover and in-text images).</p>
</div>

<form onsubmit={save} class="flex flex-col gap-4">
	<section class="overflow-hidden rounded-xl border border-border bg-card">
		<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">Image generation models</h3>
		</div>
		<div class="flex flex-col gap-4 p-5">
			<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
				<div class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Cover provider</span>
					<SelectField bind:value={f.image_cover_provider} options={[{ value: "", label: "— Select a connection —" }, ...coverOpts]} onchange={(v) => providerChanged("cover", v)} />
					{#if !coverOpts.length}<span class="text-xs text-muted-foreground">No image connection yet — add one on the Connections tab.</span>{/if}
				</div>
				<label class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Cover model</span>
					<Input bind:value={f.image_cover_model} dir="ltr" placeholder="gemini-3-pro-image" />
				</label>
				<div class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">In-text image provider</span>
					<SelectField bind:value={f.image_interior_provider} options={[{ value: "", label: "— Select a connection —" }, ...interiorOpts]} onchange={(v) => providerChanged("interior", v)} />
					{#if !interiorOpts.length}<span class="text-xs text-muted-foreground">No image connection yet — add one on the Connections tab.</span>{/if}
				</div>
				<label class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">In-text image model</span>
					<Input bind:value={f.image_interior_model} dir="ltr" placeholder="flux-2-klein-9b" />
				</label>
				<div class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Fallback provider (optional)</span>
					<SelectField bind:value={f.image_fallback_provider} options={[{ value: "", label: "No fallback" }, ...fallbackOpts]} onchange={(v) => providerChanged("fallback", v)} />
				</div>
				<label class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Fallback model</span>
					<Input bind:value={f.image_fallback_model} dir="ltr" placeholder="Empty = no fallback" />
				</label>
			</div>

			<div class="border-t border-border pt-3">
				<button type="button" class="flex items-center gap-2 text-xs font-medium text-muted-foreground" onclick={() => (advancedOpen = !advancedOpen)}>
					<ChevronDown class={`size-4 transition-transform ${advancedOpen ? "rotate-180" : ""}`} />
					Advanced — aspect ratios, formats &amp; review
				</button>
				{#if advancedOpen}
					<div class="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Cover aspect ratio</span>
							<Input bind:value={f.image_cover_aspect_ratio} placeholder="16:9" />
							<span class="text-xs text-muted-foreground">e.g. 16:9</span>
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">In-text image aspect ratio</span>
							<Input bind:value={f.image_interior_aspect_ratio} placeholder="16:9" />
							<span class="text-xs text-muted-foreground">e.g. 4:3</span>
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Minimum cover width (px)</span>
							<Input type="number" bind:value={f.image_cover_min_width} />
							<span class="text-xs leading-relaxed text-muted-foreground">At least 1200 recommended for SEO and Google Discover.</span>
						</label>
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Max in-text images</span>
							<Input type="number" bind:value={f.image_max_interior_images} />
							<span class="text-xs leading-relaxed text-muted-foreground">Hard cap; density adapts to the article length.</span>
						</label>
					</div>
					<div class="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
						<label class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Max retries</span>
							<Input type="number" bind:value={f.image_max_retries} />
							<span class="text-xs leading-relaxed text-muted-foreground">Values below 48 are raised to 48 so a provider outage does not fail the article.</span>
						</label>
						<div class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Optimization format</span>
							<SelectField bind:value={f.image_optimization_format} options={formatOptions} />
							<span class="text-xs leading-relaxed text-muted-foreground">AVIF when the server supports it; otherwise WebP.</span>
						</div>
						<div class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">Image prompt language</span>
							<SelectField bind:value={f.image_prompt_language} options={langOptions} />
							<span class="text-xs leading-relaxed text-muted-foreground">Alt and captions are always produced in the article language.</span>
						</div>
						<div class="flex flex-col gap-1.5">
							<span class="text-[0.8125rem] font-medium text-foreground/85">AI visual review</span>
							<label class="flex h-10 items-center gap-2 rounded-[10px] border border-input bg-card px-3">
								<Switch bind:checked={f.image_ai_qa_enabled} />
								<span class="text-sm text-muted-foreground">{f.image_ai_qa_enabled ? "Active" : "Inactive"}</span>
							</label>
							<span class="text-xs leading-relaxed text-muted-foreground">Optional validation with a vision model — extra cost.</span>
						</div>
					</div>
				{/if}
			</div>
		</div>
	</section>

	<section class="overflow-hidden rounded-xl border border-border bg-card">
		<button type="button" class="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-start" onclick={() => (styleOpen = !styleOpen)}>
			<span class="flex flex-wrap items-center gap-2">
				<span class="mono-label text-muted-foreground">Visual style profile</span>
				<span class="text-xs text-muted-foreground">Added to every image prompt</span>
			</span>
			<ChevronDown class={`size-4 flex-none text-muted-foreground transition-transform ${styleOpen ? "rotate-180" : ""}`} />
		</button>
		{#if styleOpen}
			<div class="grid grid-cols-1 gap-4 border-t border-border p-5 sm:grid-cols-2">
				<label class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Tone and feel</span>
					<Input bind:value={f.style_tone} />
					<span class="text-xs text-muted-foreground">e.g. minimal, professional, warm</span>
				</label>
				<label class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Color palette</span>
					<Input bind:value={f.style_palette} />
					<span class="text-xs text-muted-foreground">e.g. dark blue and white</span>
				</label>
				<label class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Lighting</span>
					<Input bind:value={f.style_lighting} />
					<span class="text-xs text-muted-foreground">e.g. soft and natural</span>
				</label>
				<label class="flex flex-col gap-1.5">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Global negative prompt</span>
					<Input bind:value={f.style_negative} />
					<span class="text-xs text-muted-foreground">Added to the «no text and watermark» default.</span>
				</label>
				<label class="flex flex-col gap-1.5 sm:col-span-2">
					<span class="text-[0.8125rem] font-medium text-foreground/85">Forbidden elements</span>
					<Input bind:value={f.style_prohibited} />
					<span class="text-xs text-muted-foreground">e.g. logos, specific people's faces</span>
				</label>
			</div>
		{/if}
	</section>

	<div class="sticky bottom-4 z-10 flex justify-end rounded-xl border border-border bg-card/95 p-3 shadow-sm backdrop-blur">
		<Button type="submit" disabled={busy}><Save class="size-4" /> {busy ? "Saving…" : "Save image settings"}</Button>
	</div>
</form>

<section class="mt-4 overflow-hidden rounded-xl border border-border bg-card">
	<div class="border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">Image generation test</h3>
	</div>
	<div class="p-5">
		<p class="mb-3 text-sm text-muted-foreground">Generates one small test image with the saved cover settings (each click costs money).</p>
		<Button variant="outline" size="sm" onclick={testImage} disabled={testBusy}>
			{#if testBusy}<LoaderCircle class="size-4 animate-spin" />{:else}<ImageIcon class="size-4" />{/if}
			Image generation test
		</Button>
		{#if testResult}
			{#if testResult.error}
				<div class="mt-3 rounded-[10px] border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
					{testResult.error}{#if testResult.category} ({testResult.category}){/if}
				</div>
			{:else if testResult.data_uri}
				<div class="mt-3 flex flex-wrap items-center gap-3 text-sm">
					<img src={testResult.data_uri} alt="Test image" class="max-h-40 w-auto rounded-[10px] border border-border" width={testResult.width || 512} height={testResult.height || 512} decoding="async" />
					<div class="grid grid-cols-2 gap-2 text-xs text-muted-foreground">
						<span>{testResult.provider}</span><span dir="ltr">{testResult.model}</span>
						<span>{testResult.width}×{testResult.height}</span>
						<span>{Math.round((testResult.bytes || 0) / 1024)} KB · {((testResult.latency || 0) / 1000).toFixed(1)}s</span>
					</div>
				</div>
			{/if}
		{/if}
	</div>
</section>
