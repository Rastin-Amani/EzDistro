<script lang="ts">
	import type { Snippet } from "svelte";
	import * as Dialog from "$lib/components/ui/dialog";

	let {
		open = $bindable(false),
		title,
		description = "",
		children,
		footer,
		class: className = "",
	}: {
		open?: boolean;
		title: string;
		description?: string;
		children: Snippet;
		footer?: Snippet;
		class?: string;
	} = $props();
</script>

<Dialog.Root bind:open>
	<Dialog.Content class={`sm:max-w-xl ${className}`}>
		<div class="border-b border-border pb-4 pe-10">
			<Dialog.Title class="text-lg font-bold tracking-[-0.025em]">{title}</Dialog.Title>
			{#if description}
				<Dialog.Description class="mt-1 text-sm leading-relaxed text-muted-foreground">{description}</Dialog.Description>
			{/if}
		</div>
		<div class="-mx-1 max-h-[68vh] overflow-y-auto px-1 py-0.5">
			{@render children()}
		</div>
		{#if footer}
			<div class="border-t border-border pt-4">{@render footer()}</div>
		{/if}
	</Dialog.Content>
</Dialog.Root>
