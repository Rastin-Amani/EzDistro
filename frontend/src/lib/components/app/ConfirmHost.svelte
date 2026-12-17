<script lang="ts">
	import * as AlertDialog from "$lib/components/ui/alert-dialog";
	import { Button } from "$lib/components/ui/button";
	import { confirmState, settleConfirm } from "$lib/confirm.svelte";

	let current = $derived(confirmState.current);
</script>

<AlertDialog.Root open={!!current} onOpenChange={(open) => { if (!open && confirmState.current) settleConfirm(false); }}>
	<AlertDialog.Content>
		<AlertDialog.Header>
			<AlertDialog.Title>{current?.title ?? ""}</AlertDialog.Title>
			{#if current?.description}
				<AlertDialog.Description class="leading-relaxed">{current.description}</AlertDialog.Description>
			{/if}
		</AlertDialog.Header>
		<AlertDialog.Footer>
			<Button variant="outline" onclick={() => settleConfirm(false)}>{current?.cancelLabel ?? "Cancel"}</Button>
			<Button
				variant={current?.destructive ? "destructive" : "default"}
				onclick={() => settleConfirm(true)}
			>{current?.confirmLabel ?? "Confirm"}</Button>
		</AlertDialog.Footer>
	</AlertDialog.Content>
</AlertDialog.Root>
