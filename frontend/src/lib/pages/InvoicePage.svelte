<script lang="ts">
	import { onDestroy } from "svelte";
	import { Button } from "$lib/components/ui/button";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { getPage } from "$lib/api";
	import { router } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { locDt, moneyUsd, toInt } from "$lib/format";

	let { invoiceId }: { invoiceId: string } = $props();

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage(`/billing/invoices/${encodeURIComponent(invoiceId)}`);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load the invoice.";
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

	let invoice = $derived<Record<string, any> | null>(ctx?.invoice ?? null);
</script>

<PageHeader
	title="Invoice"
	subtitle={invoice?.invoiceNumber || "Not found"}
	eyebrow="Billing"
>
	<Button variant="ghost" size="sm" href="/billing">Back to billing</Button>
</PageHeader>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft flex flex-col gap-5" aria-busy="true">
		<div class="h-24 rounded-xl border border-border bg-card"></div>
		<div class="h-64 rounded-xl border border-border bg-card"></div>
	</div>
{:else if !invoice}
	<section class="surface p-5">
		<Empty title="Invoice not found" hint="It may belong to another account." />
	</section>
{:else}
	<div class="flex flex-col gap-5">
		<section class="surface overflow-hidden">
			<div class="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5">
				<div class="min-w-0 flex-1">
					<div class="flex items-center gap-2">
						<a href={`/billing/invoices/${invoice.id}`} class="truncate font-semibold hover:text-primary">
							{invoice.productName || invoice.productCode || "Credit pack"}
						</a>
						<StatusBadge status={invoice.status} class="h-5 px-2 text-[0.6875rem]" />
					</div>
					<p class="mt-0.5 text-xs text-muted-foreground">
						<span class="font-mono" dir="ltr">{invoice.invoiceNumber}</span>
						<span class="mx-1.5">·</span>{locDt(invoice.created)}
						{#if toInt(invoice.planDays)}<span class="mx-1.5">·</span>{toInt(invoice.planDays)} days{/if}
						{#if toInt(invoice.credits)}<span class="mx-1.5">·</span>{toInt(invoice.credits)} managed-AI credits{/if}
					</p>
				</div>
				<div class="text-end">
					<p class="font-bold tabular-nums">{moneyUsd(invoice.expectedAmountUsd)}</p>
					{#if invoice.paidAmountUsd && invoice.status === "paid"}
						<p class="text-[11px] text-success">paid {moneyUsd(invoice.paidAmountUsd)}</p>
					{/if}
				</div>
			</div>
		</section>

		<section class="surface overflow-hidden">
			<div class="border-b border-border px-5 py-3.5">
				<h2 class="mono-label text-muted-foreground">Details</h2>
			</div>
			<div class="p-5">
				<dl class="grid grid-cols-1 gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
					<div class="flex justify-between gap-4">
						<dt class="text-muted-foreground">Invoice number</dt>
						<dd class="font-mono" dir="ltr">{invoice.invoiceNumber}</dd>
					</div>
					<div class="flex justify-between gap-4">
						<dt class="text-muted-foreground">Status</dt>
						<dd><StatusBadge status={invoice.status} class="h-5 px-2 text-[0.6875rem]" /></dd>
					</div>
					<div class="flex justify-between gap-4">
						<dt class="text-muted-foreground">Product</dt>
						<dd>{invoice.productName || invoice.productCode}</dd>
					</div>
					{#if toInt(invoice.planDays)}
						<div class="flex justify-between gap-4">
							<dt class="text-muted-foreground">Plan period</dt>
							<dd class="tabular-nums">{toInt(invoice.planDays)} days</dd>
						</div>
					{/if}
					<div class="flex justify-between gap-4">
						<dt class="text-muted-foreground">Managed-AI credits</dt>
						<dd class="tabular-nums">{toInt(invoice.credits)}</dd>
					</div>
					<div class="flex justify-between gap-4">
						<dt class="text-muted-foreground">Amount due</dt>
						<dd class="tabular-nums">{moneyUsd(invoice.expectedAmountUsd)}</dd>
					</div>
					<div class="flex justify-between gap-4">
						<dt class="text-muted-foreground">Amount paid</dt>
						<dd class="tabular-nums">{moneyUsd(invoice.paidAmountUsd)}</dd>
					</div>
					<div class="flex justify-between gap-4">
						<dt class="text-muted-foreground">Provider</dt>
						<dd>{invoice.provider}</dd>
					</div>
					<div class="flex justify-between gap-4">
						<dt class="text-muted-foreground">Created</dt>
						<dd>{locDt(invoice.created)}</dd>
					</div>
					{#if invoice.paidAt}
						<div class="flex justify-between gap-4">
							<dt class="text-muted-foreground">Paid at</dt>
							<dd>{locDt(invoice.paidAt)}</dd>
						</div>
					{/if}
				</dl>
				{#if invoice.error}
					<p class="mt-4 text-xs text-warning">{invoice.error}</p>
				{/if}
				<p class="mt-4 border-t border-border pt-3 text-[11px] leading-relaxed text-muted-foreground">
					This record documents your Gumroad payment. It is not a tax invoice. Your plan is activated automatically after we verify the sale with Gumroad.
				</p>
			</div>
		</section>
	</div>
{/if}
