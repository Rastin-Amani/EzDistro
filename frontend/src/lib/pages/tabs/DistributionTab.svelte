<script lang="ts">
	import { onDestroy } from "svelte";
	import { RefreshCw, ChevronDown, Play, Trash2, CircleAlert, ExternalLink, MapPin, Link2 } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Label } from "$lib/components/ui/label";
	import { Textarea } from "$lib/components/ui/textarea";
	import { Badge } from "$lib/components/ui/badge";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, runAction, isErrorEnvelope } from "$lib/api";
	import { navigate } from "$lib/router.svelte";
	import { emitRefresh } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, locDt, toOptions } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let counts = $derived<Record<string, any>>(ctx.distribution_counts ?? {});
	let rows = $derived(listOf<Record<string, any>>(ctx.distribution_rows));
	let published = $derived(listOf<Record<string, any>>(ctx.parasite_published));
	let filter = $derived(String(ctx.distribution_filter || ""));
	let campaigns = $derived(listOf<Record<string, any>>(ctx.distribution_campaigns));
	let settings = $derived<Record<string, any>>(ctx.distribution_settings ?? {});
	let connections = $derived(listOf<Record<string, any>>(ctx.parasite_connections));
	let pages = $derived(listOf<Record<string, any>>(ctx.parasite_pages));
	let pageCount = $derived(Number(ctx.parasite_page_count ?? pages.length));
	let platforms = $derived(listOf<Record<string, any>>(ctx.parasite_platforms));
	let scopeTypes = $derived(toOptions(ctx.parasite_scope_types));
	let modes = $derived(toOptions(ctx.parasite_modes));

	const COUNT_KEYS = ["suggested", "preparing", "ready", "scheduled", "publishing", "published", "failed", "dismissed"];

	let busy = $state("");
	async function run(kind: string, fn: () => Promise<any>) {
		if (busy) return;
		busy = kind;
		await fn();
		busy = "";
	}

	// Start campaign
	let start = $state({ scope_type: "website", scope_value: "", scope_url: "", mode: "review_first", goal: "", cadence_days: "2" });
	$effect(() => {
		if (scopeTypes.length && !scopeTypes.some((s) => s.value === start.scope_type)) start.scope_type = scopeTypes[0].value;
		if (modes.length && !modes.some((s) => s.value === start.mode)) start.mode = modes.find((m) => m.value === "review_first")?.value ?? modes[0].value;
	});
	async function startCampaign(e: SubmitEvent) {
		e.preventDefault();
		await run("start", async () => {
			const env = await runAction(`/projects/${projectId}/parasite/start`, start);
			if (env.kind === "redirect" && env.location) navigate(env.location);
			else if (env.redirect) navigate(env.redirect);
			else if (!isErrorEnvelope(env)) emitRefresh("refresh");
		});
	}

	function setFilter(key: string) {
		navigate(`/projects/${projectId}?tab=distribution${key ? `&status=${encodeURIComponent(key)}` : ""}`);
	}

	// Settings
	let autoRecommend = $state(false);
	let costCap = $state("0");
	$effect(() => {
		autoRecommend = Boolean(settings.autoRecommendOnPublish);
		costCap = Number(settings.dailyCostCapUsd ?? 0).toFixed(2);
	});
	async function saveSettings(e: SubmitEvent) {
		e.preventDefault();
		await run("settings", () => act(`/projects/${projectId}/distribution/settings`, {
			auto_recommend: autoRecommend,
			daily_cost_cap: costCap,
		}));
	}

	// Connections
	let addOpen = $state(false);
	let addForm = $state({
		platform: "",
		display_name: "",
		account_name: "",
		account_urn: "",
		publication_id: "",
		subreddit: "",
		username: "",
		client_id: "",
		client_secret: "",
		redirect_uri: "",
		api_key: "",
		password: "",
		allow_link_posts: false,
		allow_auto_publish: false,
	});
	$effect(() => {
		if (platforms.length && !addForm.platform) addForm.platform = String(platforms[0].key || "");
		if (typeof window !== "undefined") {
			addForm.redirect_uri = `${window.location.origin}/auth/parasite/callback`;
		}
	});
	let platformOptions = $derived(platforms.map((p) => ({ value: String(p.key), label: `${p.name} — ${String(p.auth || "").toUpperCase()}` })));

	async function addConnection(e: SubmitEvent) {
		e.preventDefault();
		const env = await act(`/projects/${projectId}/parasite/connections`, addForm);
		if (!isErrorEnvelope(env)) {
			addOpen = false;
			addForm = { ...addForm, display_name: "", account_name: "", account_urn: "", publication_id: "", subreddit: "", username: "", client_id: "", client_secret: "", api_key: "", password: "", allow_link_posts: false, allow_auto_publish: false };
		}
	}

	let editId = $state<string | null>(null);
	let editForm = $state<Record<string, any>>({});
	function openEdit(conn: Record<string, any>) {
		editId = conn.id;
		editForm = {
			record_id: conn.id,
			platform: conn.platformKey,
			display_name: conn.name ?? "",
			account_name: conn.accountName ?? "",
			account_urn: conn.accountUrn ?? "",
			publication_id: conn.publicationId ?? "",
			subreddit: conn.subreddit ?? "",
			username: conn.username ?? "",
			client_id: conn.clientId ?? "",
			redirect_uri: conn.redirectUri ?? "",
			client_secret: "",
			api_key: "",
			password: "",
			allow_link_posts: Boolean(conn.allowLinkPosts),
			allow_auto_publish: Boolean(conn.allowAutoPublish),
		};
	}
	async function saveEdit(e: SubmitEvent) {
		e.preventDefault();
		if (!editId) return;
		const env = await act(`/projects/${projectId}/parasite/connections`, editForm);
		if (!isErrorEnvelope(env)) editId = null;
	}
	async function testConn(conn: Record<string, any>) {
		await act(`/projects/${projectId}/parasite/connections/${conn.id}/test`, {});
	}
	async function toggleConn(conn: Record<string, any>) {
		await act(`/projects/${projectId}/parasite/connections/${conn.id}/toggle`, {});
	}
	async function removeConn(conn: Record<string, any>) {
		const ok = await confirmDialog({ title: "Remove this account?", description: "Scheduled pieces that use it will stop.", confirmLabel: "Remove", destructive: true });
		if (!ok) return;
		await act(`/projects/${projectId}/parasite/connections/${conn.id}/delete`, {});
	}

	let broken = $derived(connections.filter((c) => c.health === "unhealthy"));
</script>

<div class="mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="text-xl font-bold tracking-[-0.02em]">Parasite</h2>
		<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
			Choose what to promote, connect the accounts once, and Parasite keeps planning, writing, scheduling and publishing where a platform API allows it. Every published piece records its real URL.
		</p>
	</div>
	<Button size="sm" onclick={() => run("refresh", () => act(`/projects/${projectId}/parasite/pages/refresh`, {}))} disabled={busy === "refresh"}>
		<RefreshCw class={`size-4 ${busy === "refresh" ? "animate-spin" : ""}`} />
		Refresh page map
	</Button>
</div>

<!-- Start campaign -->
<section class="surface mb-4 overflow-hidden">
	<div class="border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">What should Parasite promote?</h3>
	</div>
	<form class="grid grid-cols-1 gap-3 p-5 sm:grid-cols-2 lg:grid-cols-4" onsubmit={startCampaign}>
		<div>
			<Label>Scope</Label>
			<div class="mt-1.5"><SelectField value={start.scope_type} options={scopeTypes} onchange={(v) => (start.scope_type = v)} /></div>
		</div>
		<div>
			<Label for="scope-value">Product / service / section</Label>
			<Input id="scope-value" class="mt-1.5" maxlength={300} placeholder="Leave empty for the whole website" bind:value={start.scope_value} />
		</div>
		<div>
			<Label for="scope-url">Its URL (optional)</Label>
			<Input id="scope-url" class="mt-1.5" type="url" placeholder="https://example.com/pricing" bind:value={start.scope_url} />
		</div>
		<div>
			<Label>Mode</Label>
			<div class="mt-1.5"><SelectField value={start.mode} options={modes} onchange={(v) => (start.mode = v)} /></div>
		</div>
		<div class="sm:col-span-2">
			<Label for="scope-goal">Goal (optional)</Label>
			<Input id="scope-goal" class="mt-1.5" maxlength={4000} placeholder="e.g. get trial signups from comparison shoppers" bind:value={start.goal} />
		</div>
		<div>
			<Label for="scope-cadence">Cadence (days)</Label>
			<Input id="scope-cadence" class="mt-1.5" type="number" min="1" bind:value={start.cadence_days} />
		</div>
		<div class="flex items-end justify-end">
			<Button size="sm" type="submit" disabled={busy === "start"}>
				<Play class="size-3.5" />
				Start
			</Button>
		</div>
	</form>
</section>

<!-- Counts -->
<div class="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
	{#each COUNT_KEYS as key (key)}
		<button
			type="button"
			onclick={() => setFilter(filter === key ? "" : key)}
			class={`rounded-[12px] border px-3 py-2.5 text-left transition-colors ${filter === key ? "border-primary bg-primary/5" : "border-border bg-card hover:bg-muted/50"}`}
		>
			<span class="block font-mono text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">{key}</span>
			<span class="mt-0.5 block text-xl font-extrabold tabular-nums">{Number(counts[key] ?? 0)}</span>
		</button>
	{/each}
</div>
{#if filter}
	<button type="button" class="mb-3 rounded-lg px-2 py-1 text-xs text-destructive hover:bg-destructive/10" onclick={() => setFilter("")}>Clear filter</button>
{/if}

{#if broken.length}
	<div class="mb-4 flex items-start gap-2 rounded-[10px] border border-warning/30 bg-warning/5 px-4 py-3 text-sm text-warning">
		<CircleAlert class="mt-0.5 size-4 shrink-0" />
		<span><strong>{broken.map((b) => b.platform).join(", ")}</strong> failed its last preflight. Automatic publishing is disabled for that account; reconnect, fix the endpoint, then test again.</span>
	</div>
{/if}

<!-- Queue -->
<section class="surface mb-4 overflow-hidden">
	<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">Pieces</h3>
		<span class="text-xs tabular-nums text-muted-foreground">{rows.length}</span>
	</div>
	{#if rows.length}
		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
					<tr><th class="px-4 py-2 font-medium">Piece</th><th class="hidden px-4 py-2 font-medium md:table-cell">Target page</th><th class="px-4 py-2 font-medium">Publish</th><th class="px-4 py-2 font-medium">Status</th><th class="hidden px-4 py-2 font-medium lg:table-cell">Needs</th><th class="px-4 py-2"></th></tr>
				</thead>
				<tbody class="divide-y divide-border">
					{#each rows as o (o.id)}
						<tr class="transition-colors hover:bg-muted/30">
							<td class="max-w-64 px-4 py-2.5 text-xs">
								<a class="font-medium hover:text-primary" href={`/projects/${projectId}/distribution/${o.campaign}/opportunities/${o.id}`}>{o.draftHeadline || o.headline || o.destinationName || o.platform}</a>
								<span class="block text-muted-foreground">{o.platform}{#if o.platformAccount} · {o.platformAccount}{/if}</span>
							</td>
							<td class="hidden max-w-48 px-4 py-2.5 text-xs md:table-cell"><span class="line-clamp-2">{o.pageTitle || o.campaignTitle || "—"}</span></td>
							<td class="px-4 py-2.5 text-xs">
								{#if o.publishState && o.publishState !== "idle"}
									<StatusBadge status={o.publishState} class="text-[0.65rem]" />
								{:else}
									<Badge variant="secondary" class="text-[0.65rem]">Manual</Badge>
								{/if}
							</td>
							<td class="px-4 py-2.5"><StatusBadge status={o.status} /></td>
							<td class="hidden px-4 py-2.5 text-xs lg:table-cell">
								{#if o.dependency && o.dependency !== "none"}
									<Badge variant="secondary" class="bg-warning/15 text-warning">{o.dependency}</Badge>
								{:else}—{/if}
							</td>
							<td class="px-4 py-2.5 text-end">
								<Button variant="ghost" size="sm" href={`/projects/${projectId}/distribution/${o.campaign}/opportunities/${o.id}`}>Open</Button>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}
		<div class="p-4">
			<Empty compact title="Nothing planned yet" hint="Start a campaign above. Parasite reads the sitemap, ranks your real pages and plans pieces." />
		</div>
	{/if}
</section>

<!-- Results -->
<section class="surface mb-4 overflow-hidden">
	<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">Results</h3>
		<span class="text-xs tabular-nums text-muted-foreground">{published.length}</span>
	</div>
	{#if published.length}
		<ul class="divide-y divide-border">
			{#each published as piece (piece.id)}
				<li class="px-5 py-3">
					<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
						<a class="min-w-0 flex-1 truncate text-sm font-medium hover:text-primary" href={`/projects/${projectId}/distribution/${piece.campaign}/opportunities/${piece.id}`}>{piece.draftHeadline || piece.headline || piece.platform}</a>
						<Badge variant="secondary" class="text-[0.65rem]">{piece.platform}</Badge>
						{#if piece.platformAccount}<span class="text-xs text-muted-foreground">{piece.platformAccount}</span>{/if}
						{#if piece.verificationStatus && piece.verificationStatus !== "unverifiable"}
							<StatusBadge status={piece.verificationStatus} class="text-[0.65rem]" />
						{/if}
						<span class="text-xs tabular-nums text-muted-foreground">{locDt(piece.publishedAt)}</span>
					</div>
					{#if piece.publishedUrl}
						<a class="mt-0.5 block break-all text-xs text-primary hover:underline" href={piece.publishedUrl} target="_blank" rel="noopener">{piece.publishedUrl}</a>
					{/if}
					{#if piece.publicationId}<p class="mt-0.5 font-mono text-[0.7rem] text-muted-foreground">id {piece.publicationId}</p>{/if}
				</li>
			{/each}
		</ul>
		<p class="border-t border-border px-5 py-2 text-xs leading-relaxed text-muted-foreground">Published is not indexed, ranked or converting — these are the real ids and URLs the platform returned.</p>
	{:else}
		<div class="p-4">
			<Empty compact title="Nothing published yet" hint="Pieces publish after you schedule them (or automatically, once an account for that format is connected)." />
		</div>
	{/if}
</section>

<!-- Campaigns -->
<section class="surface mb-4 overflow-hidden">
	<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">Campaigns</h3>
		<span class="text-xs tabular-nums text-muted-foreground">{campaigns.length}</span>
	</div>
	{#if campaigns.length}
		<ul class="divide-y divide-border">
			{#each campaigns as campaign (campaign.id)}
				<li class="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
					<a class="min-w-0 flex-1 truncate text-sm font-medium hover:text-primary" href={`/projects/${projectId}/distribution/${campaign.id}`}>{campaign.title}</a>
					{#if campaign.mode}<Badge variant="secondary" class="bg-info/10 text-info text-[0.65rem]">{campaign.mode}</Badge>{/if}
					{#if campaign.scopeType}<Badge variant="secondary" class="text-[0.65rem]">{campaign.scopeType}</Badge>{/if}
					<StatusBadge status={campaign.status} />
					<span class="text-xs text-muted-foreground">{campaign.lastRunAt ? locDt(campaign.lastRunAt) : ""}</span>
				</li>
			{/each}
		</ul>
	{:else}
		<div class="p-4">
			<Empty compact title="No campaigns yet" hint="A campaign promotes a scope — the whole website, a product, a service or a section." />
		</div>
	{/if}
</section>

<!-- Connections + page map -->
<div class="mb-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
	<section class="surface overflow-hidden">
		<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">Publishing accounts</h3>
			<span class="text-xs text-muted-foreground">{connections.length}</span>
		</div>
		{#if connections.length}
			<ul class="divide-y divide-border">
				{#each connections as conn (conn.id)}
					<li class="px-5 py-3">
						<div class="flex flex-wrap items-center gap-2">
							<span class="min-w-0 flex-1 truncate text-sm font-medium">{conn.name}</span>
							<Badge variant="secondary" class="text-[0.65rem]">{conn.platform}</Badge>
							<StatusBadge status={conn.health} class="text-[0.65rem]" />
							{#if !conn.enabled}<Badge variant="secondary" class="bg-warning/15 text-warning text-[0.65rem]">Disabled</Badge>{/if}
						</div>
						<p class="mt-1 text-xs text-muted-foreground">
							{String(conn.auth || "").toUpperCase()}{#if conn.accountName} · {conn.accountName}{/if}{#if conn.destination} · {conn.destination}{/if}
							{#if conn.expiresAt} · token expires {locDt(conn.expiresAt)}{/if}
						</p>
						<p class="mt-0.5 text-xs text-muted-foreground/80">
							{#if conn.capability?.autoFormats?.length}
								Auto-publishes: {listOf(conn.capability.autoFormats).join(", ")}
							{:else}
								Manual only for every format
							{/if}
							{#if conn.capability?.manualFormats?.length} · Manual: {listOf(conn.capability.manualFormats).join(", ")}{/if}
						</p>
						{#if conn.capability?.apiVersion || conn.capability?.costPerPostWithLink}
							<p class="mt-0.5 text-xs text-muted-foreground/70">
								{#if conn.capability.apiVersion}API {conn.capability.apiVersion}{#if conn.capability.apiSunset} · sunset {conn.capability.apiSunset}{/if}{/if}
								{#if conn.capability.costPerPostWithLink} · ${Number(conn.capability.costPerPostWithLink).toFixed(2)} per link post{:else if conn.capability.costPerPost} · ${Number(conn.capability.costPerPost).toFixed(2)} per post{/if}
								{#if conn.capability.canonicalSupport} · canonical supported{/if}
							</p>
						{/if}
						{#if conn.capability?.policyNote}<p class="mt-0.5 text-xs text-muted-foreground/70">{conn.capability.policyNote}</p>{/if}
						<div class="mt-2 flex flex-wrap items-center gap-1.5">
							{#if conn.auth === "oauth"}
								<a class="inline-flex h-8 items-center gap-1 rounded-lg px-2.5 text-xs font-medium hover:bg-muted" href={`/projects/${projectId}/parasite/connections/${conn.id}/connect`}>
									<ExternalLink class="size-3.5" />
									{conn.accountUrn ? "Reconnect" : "Connect"}
								</a>
							{/if}
							<Button variant="ghost" size="sm" onclick={() => testConn(conn)}>Test</Button>
							<Button variant="ghost" size="sm" onclick={() => toggleConn(conn)}>{conn.enabled ? "Disable" : "Enable"}</Button>
							<Button variant="ghost" size="sm" class="text-destructive hover:text-destructive" onclick={() => removeConn(conn)}>
								<Trash2 class="size-3.5" />
								Remove
							</Button>
						</div>
						<details class="mt-2">
							<summary class="cursor-pointer select-none text-xs text-muted-foreground hover:text-primary">Edit account</summary>
							{#if editId === conn.id}
								<form class="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2" onsubmit={saveEdit}>
									<div><Label>Label</Label><Input class="mt-1" bind:value={editForm.display_name} /></div>
									<div><Label>Account name</Label><Input class="mt-1" bind:value={editForm.account_name} /></div>
									<div><Label>Account URN / publication / subreddit</Label><Input class="mt-1" bind:value={editForm.account_urn} /></div>
									<div><Label>Publication ID (Hashnode)</Label><Input class="mt-1" bind:value={editForm.publication_id} /></div>
									<div><Label>Subreddit (Reddit)</Label><Input class="mt-1" bind:value={editForm.subreddit} /></div>
									<div><Label>Username</Label><Input class="mt-1" bind:value={editForm.username} /></div>
									<div><Label>OAuth client ID</Label><Input class="mt-1" bind:value={editForm.client_id} /></div>
									<div><Label>OAuth client secret (blank keeps it)</Label><Input class="mt-1" type="password" autocomplete="new-password" bind:value={editForm.client_secret} /></div>
									<div><Label>API key / access token (blank keeps it)</Label><Input class="mt-1" type="password" autocomplete="new-password" bind:value={editForm.api_key} /></div>
									<div><Label>Password (blank keeps it)</Label><Input class="mt-1" type="password" autocomplete="new-password" bind:value={editForm.password} /></div>
									{#if conn.capability?.linkOptIn}
										<label class="flex items-start gap-2 text-xs sm:col-span-2">
											<input type="checkbox" class="mt-0.5 size-3.5 accent-primary" bind:checked={editForm.allow_link_posts} />
											<span>Allow posts that contain a link. {conn.platform} charges more for these, and the daily cost cap still applies.</span>
										</label>
									{/if}
									{#if conn.capability?.autoOptIn}
										<label class="flex items-start gap-2 text-xs sm:col-span-2">
											<input type="checkbox" class="mt-0.5 size-3.5 accent-primary" bind:checked={editForm.allow_auto_publish} />
											<span>Allow automatic posting from this account. Read the destination's current rules first — automated posting can get an account banned.</span>
										</label>
									{/if}
									<div class="sm:col-span-2"><Label>Redirect URL</Label><Input class="mt-1" bind:value={editForm.redirect_uri} /></div>
									<div class="flex justify-end gap-2 sm:col-span-2">
										<Button variant="ghost" size="sm" type="button" onclick={() => (editId = null)}>Cancel</Button>
										<Button size="sm" type="submit">Save changes</Button>
									</div>
								</form>
							{:else}
								<button type="button" class="mt-1 block text-xs text-primary hover:underline" onclick={() => openEdit(conn)}>Edit details</button>
							{/if}
						</details>
					</li>
				{/each}
			</ul>
		{:else}
			<div class="p-4">
				<Empty compact title="No publishing accounts" hint="Connect an account to publish automatically; without one, pieces stay prepared drafts." />
			</div>
		{/if}
		<div class="border-t border-border">
			<button type="button" class="flex w-full items-center gap-2 px-5 py-3 text-left" onclick={() => (addOpen = !addOpen)}>
				<span class="mono-label text-muted-foreground">Add an account</span>
				<ChevronDown class={`ms-auto size-4 text-muted-foreground transition-transform ${addOpen ? "rotate-180" : ""}`} />
			</button>
			{#if addOpen}
				<form class="grid grid-cols-1 gap-2 border-t border-border p-5 sm:grid-cols-2" onsubmit={addConnection}>
					<div>
						<Label>Platform</Label>
						<div class="mt-1"><SelectField value={addForm.platform} options={platformOptions} onchange={(v) => (addForm.platform = v)} /></div>
					</div>
					<div><Label>Label</Label><Input class="mt-1" placeholder="e.g. Company page" bind:value={addForm.display_name} /></div>
					<div><Label>Account name</Label><Input class="mt-1" bind:value={addForm.account_name} /></div>
					<div><Label>LinkedIn account URN</Label><Input class="mt-1" placeholder="urn:li:person:… or urn:li:organization:…" bind:value={addForm.account_urn} /></div>
					<div><Label>Publication ID (Hashnode)</Label><Input class="mt-1" placeholder="e.g. 64f…abc" bind:value={addForm.publication_id} /></div>
					<div><Label>Subreddit</Label><Input class="mt-1" placeholder="e.g. webdev" bind:value={addForm.subreddit} /></div>
					<div><Label>Username</Label><Input class="mt-1" bind:value={addForm.username} /></div>
					<div><Label>OAuth client ID</Label><Input class="mt-1" bind:value={addForm.client_id} /></div>
					<div><Label>OAuth client secret</Label><Input class="mt-1" type="password" autocomplete="new-password" bind:value={addForm.client_secret} /></div>
					<div class="sm:col-span-2"><Label>Redirect URL (use exactly)</Label><Input class="mt-1" bind:value={addForm.redirect_uri} /></div>
					<div><Label>API key / access token</Label><Input class="mt-1" type="password" autocomplete="new-password" bind:value={addForm.api_key} /></div>
					<div><Label>Password (Reddit script app)</Label><Input class="mt-1" type="password" autocomplete="new-password" bind:value={addForm.password} /></div>
					<label class="flex items-start gap-2 text-xs">
						<input type="checkbox" class="mt-0.5 size-3.5 accent-primary" bind:checked={addForm.allow_link_posts} />
						<span>Allow link posts (X only — costs more per post).</span>
					</label>
					<label class="flex items-start gap-2 text-xs">
						<input type="checkbox" class="mt-0.5 size-3.5 accent-primary" bind:checked={addForm.allow_auto_publish} />
						<span>Allow automatic posting (Reddit only — read the subreddit rules first).</span>
					</label>
					<div class="flex justify-end sm:col-span-2">
						<Button size="sm" type="submit">Save account</Button>
					</div>
					<p class="text-xs leading-relaxed text-muted-foreground sm:col-span-2">
						Secrets are encrypted at rest and never shown again. LinkedIn: save the client ID/secret and the exact redirect URL, then press Connect. Manual platforms stay prepared drafts.
					</p>
				</form>
			{/if}
		</div>
	</section>

	<section class="surface overflow-hidden">
		<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">Page map</h3>
			<span class="text-xs tabular-nums text-muted-foreground">{pageCount}</span>
		</div>
		{#if pages.length}
			<ul class="max-h-80 divide-y divide-border overflow-auto">
				{#each pages.slice(0, 60) as page, i (i)}
					<li class="flex flex-wrap items-center gap-2 px-5 py-2 text-xs">
						<Badge variant="secondary" class="text-[0.65rem]">{page.kind}</Badge>
						<a class="min-w-0 flex-1 truncate hover:text-primary" href={page.url} target="_blank" rel="noopener">{page.title || page.url}</a>
						{#if !page.suitable}<Badge variant="secondary" class="bg-warning/15 text-warning text-[0.65rem]" title={page.reason}>unsuitable</Badge>{/if}
					</li>
				{/each}
			</ul>
			{#if pageCount > 60}<p class="px-5 py-2 text-xs text-muted-foreground">+ {pageCount - 60} more</p>{/if}
		{:else}
			<div class="p-4">
				<Empty compact title="Page map is empty" hint="Set the website URL in Settings, then press “Refresh page map”." />
			</div>
		{/if}
	</section>
</div>

<!-- Settings + catalog -->
<div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
	<section class="surface overflow-hidden">
		<div class="border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">Settings</h3>
		</div>
		<form class="flex flex-col gap-3 p-5" onsubmit={saveSettings}>
			<label class="flex cursor-pointer items-start gap-3 text-sm">
				<input type="checkbox" class="mt-0.5 size-4 accent-primary" bind:checked={autoRecommend} />
				<span>
					<span class="font-medium">Start Parasite when a new article goes live</span>
					<span class="mt-0.5 block text-xs text-muted-foreground">Creates the campaign in review mode. Nothing is published without your connected account and mode.</span>
				</span>
			</label>
			<div class="flex flex-col gap-1 text-sm">
				<Label for="cost-cap">Daily cost cap (USD)</Label>
				<Input id="cost-cap" type="number" min="0" step="0.01" class="w-40" bind:value={costCap} />
				<span class="text-xs text-muted-foreground">0 = no cap. A publish is refused before sending when today's recorded cost (UTC day) would exceed it. Metered platforms (X) charge more for a link post.</span>
			</div>
			<div class="flex justify-end">
				<Button size="sm" type="submit" disabled={busy === "settings"}>Save</Button>
			</div>
		</form>
	</section>

	<section class="surface overflow-hidden">
		<div class="border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">Platforms and their limits</h3>
		</div>
		<div class="p-5">
			<ul class="flex flex-col gap-3 text-sm">
				{#each platforms as p (p.key)}
					<li>
						<p class="flex flex-wrap items-center gap-1.5 font-medium">
							{p.name}
							{#if listOf(p.auto_formats).length}
								<Badge variant="secondary" class="bg-success/12 text-success text-[0.65rem]">auto: {listOf(p.auto_formats).join(", ")}</Badge>
							{:else}
								<Badge variant="secondary" class="bg-warning/15 text-warning text-[0.65rem]">manual only</Badge>
							{/if}
						</p>
						<p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">{p.description}</p>
						<p class="mt-1 text-xs leading-relaxed text-muted-foreground"><b>Links:</b> {p.link_policy}</p>
					</li>
				{/each}
			</ul>
		</div>
	</section>
</div>
