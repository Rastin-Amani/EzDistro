<script lang="ts">
	let {
		loader,
		props = {},
	}: {
		loader: () => Promise<any>;
		props?: Record<string, any>;
	} = $props();

	let Component = $state<any>(null);
	let failed = $state(false);

	$effect(() => {
		const load = loader;
		let active = true;
		Component = null;
		failed = false;
		load()
			.then((mod) => {
				if (active) Component = mod.default;
			})
			.catch(() => {
				if (active) failed = true;
			});
		return () => {
			active = false;
		};
	});
</script>

{#if Component}
	<Component {...props} />
{:else if failed}
	<div class="surface border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">Could not load this page. Check your connection and reload.</p>
	</div>
{:else}
	<div class="animate-pulse-soft space-y-5" aria-busy="true">
		<div class="h-24 rounded-[18px] border border-border bg-card"></div>
		<div class="h-11 rounded-full border border-border bg-card"></div>
		<div class="h-80 rounded-[18px] border border-border bg-card"></div>
	</div>
{/if}
