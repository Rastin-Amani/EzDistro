<script lang="ts">
	import { onDestroy } from "svelte";
	import { LoaderCircle } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { getPage, runAction } from "$lib/api";
	import { router } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { listOf, toInt, locDate, locDt, moneyUsd, moneyCents } from "$lib/format";

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;
	let overrides = $state<Record<string, Record<string, any>>>({});

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage("/billing");
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
				overrides = {};
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load billing.";
			}
		} finally {
			if (showSpinner) stopLoading();
		}
	}

	$effect(() => {
		void router.url;
		void load();
	});
	const off = onRefresh(() => void load(false));
	onDestroy(off);

	let overview = $derived<Record<string, any>>(ctx?.overview ?? {});
	let products = $derived(listOf<Record<string, any>>(ctx?.products ?? overview.products));
	let invoicesRaw = $derived(listOf<Record<string, any>>(ctx?.invoices ?? overview.invoices));
	let configured = $derived(Boolean(ctx?.configured ?? overview.configured));
	let plan = $derived<Record<string, any> | null>(overview.plan ?? null);
	let invoices = $derived(invoicesRaw.map((inv) => overrides[String(inv.id)] ?? inv));
	let checking = $state<Record<string, boolean>>({});

	async function checkout(p: Record<string, any>) {
		await runAction("/billing/checkout", { product_code: String(p.code ?? "") });
	}

	async function checkStatus(inv: Record<string, any>) {
		const id = String(inv.id);
		if (checking[id]) return;
		checking = { ...checking, [id]: true };
		try {
			const env = await runAction(`/billing/invoices/${id}/check`, {});
			const updated = env.kind === "template" ? env.context?.invoice : null;
			if (updated && updated.id) {
				overrides = { ...overrides, [String(updated.id)]: updated };
			}
		} finally {
			const next = { ...checking };
			delete next[id];
			checking = next;
		}
	}

	function productType(p: Record<string, any>): { label: string; class: string } {
		if (p.type === "plan") return { label: "Plan", class: "bg-primary/10 text-primary" };
		if (p.type === "credit_pack") return { label: "Top-up", class: "bg-secondary text-secondary-foreground" };
		return { label: "One-time", class: "bg-secondary text-secondary-foreground" };
	}

	function isLinked(p: Record<string, any>): boolean {
		return Boolean(p.gumroadPermalink && p.gumroadProductId);
	}

	function checkoutLabel(p: Record<string, any>): string {
		if (!isLinked(p)) return "Not available";
		if (p.type === "plan") return "Pay for period";
		if (p.type === "credit_pack") return "Buy top-up";
		return "Buy";
	}

	function invoiceActionable(inv: Record<string, any>): boolean {
		return ["pending", "awaiting_payment", "partially_paid"].includes(String(inv.status));
	}
</script>

<PageHeader title="Billing" subtitle="Your hosting plan, managed-AI allowance and payment history." />

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft flex flex-col gap-5" aria-busy="true">
		<div class="h-28 rounded-xl border border-border bg-card"></div>
		<div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
			{#each [1, 2, 3, 4] as i (i)}
				<div class="h-28 rounded-xl border border-border bg-card"></div>
			{/each}
		</div>
		<div class="h-72 rounded-xl border border-border bg-card"></div>
	</div>
{:else}
	<div class="flex flex-col gap-5">
		{#if !overview.billing_enabled}
			<div class="flex items-start gap-3 rounded-xl border border-border bg-card p-5">
				<Badge variant="secondary" class={overview.billing_requested ? "mt-0.5 bg-warning/15 text-warning" : "mt-0.5 bg-secondary text-secondary-foreground"}>
					{overview.billing_requested ? "Setup" : "Disabled"}
				</Badge>
				<div class="min-w-0 text-sm">
					{#if overview.billing_requested}
						<p class="font-semibold">Payment provider not configured</p>
						<p class="mt-1 leading-relaxed text-muted-foreground">
							Billing stays off until Gumroad is connected. Set GUMROAD_ACCESS_TOKEN and GUMROAD_WEBHOOK_SECRET, then link each plan to a Gumroad product.
						</p>
					{:else}
						<p class="font-semibold">Billing is turned off</p>
						<p class="mt-1 leading-relaxed text-muted-foreground">
							This instance is not metered — every feature is available and article generation is free. An operator can enable plans in the server settings.
						</p>
					{/if}
				</div>
			</div>
		{/if}

		<section class="surface overflow-hidden">
			<div class="border-b border-border px-5 py-3.5">
				<h2 class="mono-label text-muted-foreground">Current plan</h2>
			</div>
			<div class="p-5">
				{#if plan}
					<div class="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
						<div class="min-w-0">
							<div class="flex items-center gap-2">
								<span class="font-bold">{plan.planName}</span>
								<span class="inline-flex items-center gap-1.5 text-xs font-medium"><span class="size-1.5 rounded-full bg-success" aria-hidden="true"></span>Active</span>
							</div>
							<p class="mt-1 text-xs text-muted-foreground">
								Renews / expires {locDate(plan.expiresAt)}
								<span class="mx-1.5">·</span>Unlimited projects
							</p>
						</div>
						{#if overview.billing_enabled}
							<Button variant="ghost" size="sm" href="#plans">Extend plan</Button>
						{/if}
					</div>
				{:else}
					<div class="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
						<div class="min-w-0">
							<p class="font-semibold">No active plan</p>
							<p class="mt-1 text-xs leading-relaxed text-muted-foreground">
								Projects with your own provider keys are free and unmetered. A plan adds managed hosting and optionally managed AI.
							</p>
						</div>
						{#if overview.billing_enabled}
							<Button variant="outline" size="sm" href="#plans" class="bg-card">View plans</Button>
						{/if}
					</div>
				{/if}
			</div>
		</section>

		<div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
			<div class="surface flex flex-col gap-1.5 p-4">
				<span class="flex items-center gap-2 mono-label text-muted-foreground">
					<span class="size-1.5 flex-none rounded-full bg-success" aria-hidden="true"></span>
					Managed-AI articles left
				</span>
				<span class="truncate text-[1.75rem] font-extrabold leading-none tracking-[-0.04em] tabular-nums">{overview.billing_enabled ? toInt(overview.managed_articles_remaining) : "Unlimited"}</span>
				<span class="text-xs text-muted-foreground">{overview.billing_enabled ? "one credit per article" : "not metered"}</span>
			</div>
			<div class="surface flex flex-col gap-1.5 p-4">
				<span class="flex items-center gap-2 mono-label text-muted-foreground">
					<span class="size-1.5 flex-none rounded-full bg-info" aria-hidden="true"></span>
					Managed-AI credits
				</span>
				<span class="truncate text-[1.75rem] font-extrabold leading-none tracking-[-0.04em] tabular-nums">{overview.billing_enabled ? toInt(overview.managed_credits) : "Unlimited"}</span>
				<span class="text-xs text-muted-foreground">{overview.billing_enabled ? "top-ups add here" : "not metered"}</span>
			</div>
			<div class="surface flex flex-col gap-1.5 p-4">
				<span class="flex items-center gap-2 mono-label text-muted-foreground">
					<span class="size-1.5 flex-none rounded-full bg-primary" aria-hidden="true"></span>
					Plan
				</span>
				<span class="truncate text-[1.1rem] font-extrabold leading-tight tracking-[-0.03em]">{plan ? plan.planName : "None"}</span>
				<span class="text-xs text-muted-foreground">{plan ? "active" : "bring your own keys"}</span>
			</div>
			<div class="surface flex flex-col gap-1.5 p-4">
				<span class="flex items-center gap-2 mono-label text-muted-foreground">
					<span class="size-1.5 flex-none rounded-full bg-muted-foreground/50" aria-hidden="true"></span>
					Projects
				</span>
				<span class="text-[1.1rem] font-extrabold leading-tight tracking-[-0.03em]">Unlimited</span>
				<span class="text-xs text-muted-foreground">all plans, no per-project fees</span>
			</div>
		</div>

		{#if overview.billing_enabled}
		<section id="plans" class="scroll-mt-6">
			<div class="mb-3 flex flex-wrap items-baseline justify-between gap-2">
				<h2 class="text-lg font-semibold tracking-[-0.02em]">Plans</h2>
				<span class="text-xs text-muted-foreground">Prepaid periods · secure checkout via Gumroad</span>
			</div>
				{#if products.length}
					<div class="grid grid-cols-1 gap-4 sm:grid-cols-3">
						{#each products as p (p.code)}
							{@const pt = productType(p)}
							{@const linked = isLinked(p)}
							<div class="surface flex flex-col gap-3 p-5">
								<div>
									<div class="flex flex-wrap items-center gap-2">
										<p class="font-bold">{p.name}</p>
										<Badge variant="secondary" class={`text-xs ${pt.class}`}>{pt.label}</Badge>
									</div>
									{#if p.description}
										<p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">{p.description}</p>
									{/if}
								</div>
								<div class="flex items-baseline gap-2">
									<span class="text-2xl font-extrabold tabular-nums">{moneyCents(p.priceCents)}</span>
									<span class="text-xs text-muted-foreground">
										{p.currency}{#if toInt(p.planDays)} / {toInt(p.planDays)} days{/if}
									</span>
								</div>
								<ul class="flex flex-col gap-1.5 text-xs text-muted-foreground">
									{#if toInt(p.credits)}
										<li class="flex items-start gap-2">
											<span class="mt-1.5 size-1.5 shrink-0 rounded-full bg-foreground/30" aria-hidden="true"></span>
											<span>{toInt(p.credits)} managed-AI articles</span>
										</li>
									{/if}
									{#if toInt(p.planDays)}
										<li class="flex items-start gap-2">
											<span class="mt-1.5 size-1.5 shrink-0 rounded-full bg-foreground/30" aria-hidden="true"></span>
											<span>{toInt(p.planDays)} days of hosting</span>
										</li>
									{/if}
									{#each listOf<string>(p.features) as feature (feature)}
										<li class="flex items-start gap-2">
											<span class="mt-1.5 size-1.5 shrink-0 rounded-full bg-foreground/30" aria-hidden="true"></span>
											<span>{feature}</span>
										</li>
									{/each}
								</ul>
								<Button
									variant={p.type === "plan" ? "default" : "ghost"}
									size="sm"
									class="mt-auto w-full"
									disabled={!configured || !linked}
									title={configured && !linked ? "This plan is not linked to a Gumroad product yet." : undefined}
									onclick={() => void checkout(p)}
								>{checkoutLabel(p)}</Button>
							</div>
						{/each}
					</div>
				{:else}
					<Empty compact title="No plans available" hint="An operator can add products in the PocketBase admin." />
				{/if}
		</section>
		{/if}

		<section class="surface overflow-hidden">
			<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h2 class="mono-label text-muted-foreground">Payment history</h2>
				<span class="text-xs text-muted-foreground">Your most recent purchases</span>
			</div>
			{#if invoices.length}
				<ul class="divide-y divide-border">
					{#each invoices as inv (inv.id)}
						<li>
							<div class="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5">
								<div class="min-w-0 flex-1">
									<div class="flex items-center gap-2">
										<a href={`/billing/invoices/${inv.id}`} class="truncate font-semibold hover:text-primary">
											{inv.productName || inv.productCode || "Credit pack"}
										</a>
										<StatusBadge status={inv.status} class="h-5 px-2 text-xs" />
									</div>
									<p class="mt-0.5 text-xs text-muted-foreground">
										<span class="font-mono" dir="ltr">{inv.invoiceNumber}</span>
										<span class="mx-1.5">·</span>{locDt(inv.created)}
										{#if toInt(inv.planDays)}<span class="mx-1.5">·</span>{toInt(inv.planDays)} days{/if}
										{#if toInt(inv.credits)}<span class="mx-1.5">·</span>{toInt(inv.credits)} managed-AI credits{/if}
									</p>
								</div>
								<div class="text-end">
									<p class="font-bold tabular-nums">{moneyUsd(inv.expectedAmountUsd)}</p>
									{#if inv.paidAmountUsd && inv.status === "paid"}
										<p class="text-xs text-success">paid {moneyUsd(inv.paidAmountUsd)}</p>
									{/if}
								</div>
								{#if invoiceActionable(inv)}
									<Button
										variant="ghost"
										size="xs"
										class="shrink-0"
										disabled={Boolean(checking[String(inv.id)])}
										aria-label="Check payment status"
										onclick={() => void checkStatus(inv)}
									>
										{#if checking[String(inv.id)]}
											<LoaderCircle class="size-3 animate-spin" />
										{/if}
										Check status
									</Button>
								{/if}
							</div>
						</li>
					{/each}
				</ul>
			{:else}
				<div class="p-5">
					<Empty compact title="No payments yet" hint="Plan and top-up purchases will appear here." />
				</div>
			{/if}
		</section>
	</div>
{/if}
