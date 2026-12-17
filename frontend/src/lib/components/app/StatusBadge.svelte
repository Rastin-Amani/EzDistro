<script lang="ts">
	import { Badge } from "$lib/components/ui/badge";
	import { statusLabel, statusTone, type StatusTone } from "$lib/format";

	let {
		status,
		label = undefined,
		tone = undefined,
		class: className = "",
	}: { status: string | null | undefined; label?: string; tone?: StatusTone; class?: string } = $props();

	const toneClass: Record<StatusTone, string> = {
		neutral: "border-border/70 bg-secondary text-secondary-foreground",
		info: "border-info/15 bg-info/10 text-info",
		success: "border-success/15 bg-success/10 text-success",
		warning: "border-warning/15 bg-warning/12 text-warning",
		error: "border-destructive/15 bg-destructive/10 text-destructive",
	};
	const dotClass: Record<StatusTone, string> = {
		neutral: "bg-muted-foreground/55",
		info: "bg-info",
		success: "bg-success",
		warning: "bg-warning",
		error: "bg-destructive",
	};
	let resolvedTone = $derived(tone ?? statusTone(status));
</script>

<Badge variant="secondary" class={`${toneClass[resolvedTone]} ${className}`}>
	<span class={`size-1.5 flex-none rounded-full ${dotClass[resolvedTone]}`} aria-hidden="true"></span>
	{label ?? statusLabel(status)}
</Badge>
