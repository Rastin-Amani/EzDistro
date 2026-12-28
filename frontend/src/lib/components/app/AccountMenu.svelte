<script lang="ts">
	import { BookOpen, ChevronDown, CreditCard, LogOut } from "@lucide/svelte";
	import * as DropdownMenu from "$lib/components/ui/dropdown-menu";
	import { navigate } from "$lib/router.svelte";
	import { runAction } from "$lib/api";

	let { user, compact = false }: { user: Record<string, any> | null | undefined; compact?: boolean } = $props();

	let email = $derived(String(user?.email || user?.id || ""));
	let name = $derived(String(user?.name || user?.displayName || ""));
	let initial = $derived((name || email || "?").slice(0, 1).toUpperCase());

	async function signOut() {
		await runAction("/logout", {}, "POST");
		navigate("/login", { replace: true });
	}
</script>

<DropdownMenu.Root>
	<DropdownMenu.Trigger>
		{#snippet child({ props })}
			<button
				{...props}
				type="button"
				class={compact
					? "grid size-10 flex-none place-items-center p-1"
					: "flex min-w-0 flex-1 items-center gap-2 rounded-lg px-2 py-2 text-start text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"}
				aria-label="Account"
				aria-haspopup="menu"
			>
				<span class={`grid flex-none place-items-center rounded-lg bg-primary text-xs font-bold uppercase text-primary-foreground ${compact ? "size-8" : "size-7"}`} aria-hidden="true">{initial}</span>
				{#if !compact}
					<span class="flex min-w-0 flex-1 flex-col leading-tight">
						{#if name}
							<span class="truncate text-[0.8125rem] font-semibold text-foreground">{name}</span>
						{/if}
						<span class={`truncate text-xs ${name ? "text-muted-foreground" : "font-medium text-foreground"}`}>{email}</span>
					</span>
					<ChevronDown class="size-3.5 flex-none text-muted-foreground" />
				{/if}
			</button>
		{/snippet}
	</DropdownMenu.Trigger>
	<DropdownMenu.Content align="end" side={compact ? "bottom" : "top"} class="w-64">
		<div class="flex items-center gap-2.5 px-2 py-1.5">
			<span class="grid size-9 flex-none place-items-center rounded-lg bg-primary text-xs font-bold uppercase text-primary-foreground" aria-hidden="true">{initial}</span>
			<div class="min-w-0">
				{#if name}<p class="truncate text-sm font-semibold">{name}</p>{/if}
				<p class="truncate text-xs text-muted-foreground">{email}</p>
			</div>
		</div>
		<DropdownMenu.Separator />
		<DropdownMenu.Item onSelect={() => navigate("/billing")}>
			<CreditCard class="size-4" />
			Plan &amp; billing
		</DropdownMenu.Item>
		<DropdownMenu.Item onSelect={() => window.open("/help/README.md", "_blank", "noopener")}>
			<BookOpen class="size-4" />
			Help &amp; docs
		</DropdownMenu.Item>
		<DropdownMenu.Separator />
		<DropdownMenu.Item onSelect={signOut} class="text-destructive focus:text-destructive">
			<LogOut class="size-4" />
			Sign out
		</DropdownMenu.Item>
	</DropdownMenu.Content>
</DropdownMenu.Root>
